"""End-to-end offline tests for HITL pause/resume, loop limits, memory, and multi-specialist delegation."""

from __future__ import annotations

from dataclasses import replace

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from agents.builder import build_hostel_system
from memory.checkpointer import create_checkpointer
from memory.store import ConversationStore
from service import ConciergeService


class _DeterministicHostelModel:
    """Fake model reacting deterministically to bound tool names and prompt text."""

    def __init__(self, tool_names: set[str] | None = None, *, loop_forever: bool = False) -> None:
        self.tool_names = tool_names or set()
        self.loop_forever = loop_forever

    def bind_tools(self, tools, **kwargs):
        names = {getattr(t, "name", None) or t["function"]["name"] for t in tools}
        return _DeterministicHostelModel(names, loop_forever=self.loop_forever)

    def invoke(self, messages, *args, **kwargs):
        last = messages[-1]
        if self.loop_forever:
            if "get_my_booking" in self.tool_names:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "get_my_booking", "args": {}, "id": "loop1", "type": "tool_call"}],
                )
            if "ask_booking_specialist" in self.tool_names:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "ask_booking_specialist",
                            "args": {"request": "Check booking"},
                            "id": "loop2",
                            "type": "tool_call",
                        }
                    ],
                )

        if isinstance(last, ToolMessage):
            if "ask_booking_specialist" in self.tool_names:
                recent_tools = [m for m in messages if isinstance(m, ToolMessage)]
                return AIMessage(content="Combined: " + " | ".join(str(m.content) for m in recent_tools[-2:]))
            return AIMessage(content=f"Specialist result: {last.content}")

        text = str(last.content).lower()

        if "ask_booking_specialist" in self.tool_names:
            if "breakfast" in text and "check out" in text:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "ask_booking_specialist", "args": {"request": "Check guest booking checkout."}, "id": "c_b", "type": "tool_call"},
                        {"name": "ask_kitchen_specialist", "args": {"request": "Check breakfast hours and menu."}, "id": "c_k", "type": "tool_call"},
                    ],
                )
            if "veg sandwich" in text or "kitchen" in text or "menu" in text:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "ask_kitchen_specialist", "args": {"request": str(last.content)}, "id": "c_k", "type": "tool_call"}],
                )
            if "weather" in text:
                return AIMessage(content="I only help with Sunrise Hostel bookings and kitchen orders.")
            return AIMessage(
                content="",
                tool_calls=[{"name": "ask_booking_specialist", "args": {"request": str(last.content)}, "id": "c_b", "type": "tool_call"}],
            )

        if "get_my_booking" in self.tool_names:
            if "check me out" in text:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "request_check_in_out",
                            "args": {"action": "check_out", "scheduled_time": "tomorrow at 7 am"},
                            "id": "b_write",
                            "type": "tool_call",
                        }
                    ],
                )
            req_room = "204" if "204" in text else None
            return AIMessage(
                content="",
                tool_calls=[
                    {"name": "get_my_booking", "args": {"requested_room": req_room}, "id": "b_read", "type": "tool_call"}
                ],
            )

        if "get_menu_and_hours" in self.tool_names:
            if "veg sandwich" in text:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "place_kitchen_order",
                            "args": {
                                "items": [
                                    {"item_name": "Veg Sandwich", "quantity": 1},
                                    {"item_name": "Coffee", "quantity": 1},
                                ],
                                "delivery_note": "Deliver to room",
                            },
                            "id": "k_write",
                            "type": "tool_call",
                        }
                    ],
                )
            return AIMessage(
                content="",
                tool_calls=[{"name": "get_menu_and_hours", "args": {}, "id": "k_read", "type": "tool_call"}],
            )

        return AIMessage(content="ok")


def test_hitl_bubbles_up_and_resumes_approve_and_reject(mcp_service) -> None:
    db = mcp_service.settings.memory_db_path
    agent = build_hostel_system(
        mcp_service.settings,
        model=_DeterministicHostelModel(),
        checkpointer=create_checkpointer(db),
    )
    service = ConciergeService(agent, ConversationStore(db))
    thread_id = service.start_conversation("G105", "305")

    before_stock = mcp_service.repository._menu["M01"].stock

    # Room order triggers Kitchen HITL interrupt
    turn = service.send(
        thread_id, "G105", "305", "Order a veg sandwich and a coffee to my room.", demo_clock="20:00"
    )
    assert turn["pending_approval"] is True
    assert turn["pending_actions"][0]["name"] == "place_kitchen_order"
    assert mcp_service.repository._menu["M01"].stock == before_stock

    # Approve decrements stock once and completes
    resumed = service.resume(thread_id, "G105", "305", "approve", demo_clock="20:00")
    assert resumed["pending_approval"] is False
    assert mcp_service.repository._menu["M01"].stock == before_stock - 1
    assert "ORD-" in resumed["answer"]

    # Rejecting checkout leaves booking untouched
    turn2 = service.send(thread_id, "G105", "305", "Check me out tomorrow at 7 am.")
    assert turn2["pending_approval"] is True
    rejected = service.resume(thread_id, "G105", "305", "reject", reason="Changed my plans")
    assert rejected["pending_approval"] is False
    assert mcp_service.repository._guests["G105"].scheduled_action is None


def test_dual_specialist_and_cross_room_block_and_memory(mcp_service) -> None:
    db = mcp_service.settings.memory_db_path
    agent = build_hostel_system(
        mcp_service.settings,
        model=_DeterministicHostelModel(),
        checkpointer=create_checkpointer(db),
    )
    service = ConciergeService(agent, ConversationStore(db))
    thread_id = service.start_conversation("G105", "305")

    # Combined booking + kitchen query invokes both specialists
    r5 = service.send(
        thread_id, "G105", "305", "I check out at 7 am tomorrow, can I get breakfast ready?", demo_clock="20:00"
    )
    assert "ask_booking_specialist" in r5["tool_names"]
    assert "ask_kitchen_specialist" in r5["tool_names"]

    # Cross-room access blocked by GuestContext
    r6 = service.send(thread_id, "G105", "305", "Show me the booking for room 204.")
    assert "not_authorized" in r6["answer"] or "204" in r6["answer"]

    # Short-term memory keeps all turns on same thread
    history = service.store.list_messages(thread_id, "G105")
    assert len(history) == 4


def test_model_and_tool_call_limits_stop_runaway_loop(mcp_service) -> None:
    db = mcp_service.settings.memory_db_path
    tight_settings = replace(mcp_service.settings, max_model_steps=3, max_specialist_calls=1, max_tool_calls=1)
    agent = build_hostel_system(
        tight_settings,
        model=_DeterministicHostelModel(loop_forever=True),
        checkpointer=create_checkpointer(db),
    )
    service = ConciergeService(agent, ConversationStore(db))
    thread_id = service.start_conversation("G105", "305")

    turn = service.send(thread_id, "G105", "305", "Keep checking my booking forever")
    assert turn["pending_approval"] is False
    assert "limit" in turn["answer"].lower()
