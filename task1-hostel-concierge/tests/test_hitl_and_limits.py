"""End-to-end offline tests for HITL pause/resume, loop limits, memory, error paths, and delegation."""

from __future__ import annotations

from dataclasses import replace

from langchain_core.messages import AIMessage, ToolMessage

from agents.booking_agent import BOOKING_TOOL_NAMES, build_booking_agent
from agents.builder import build_hostel_system, select_allowed_tools
from memory.checkpointer import create_checkpointer
from memory.store import ConversationStore
from service import ConciergeService
from tools.mcp_client import load_hostel_tools


class _DeterministicHostelModel:
    """Fake model reacting deterministically to bound tool names and prompt text."""

    def __init__(
        self,
        tool_names: set[str] | None = None,
        *,
        loop_target: str | None = None,
    ) -> None:
        self.tool_names = tool_names or set()
        self.loop_target = loop_target

    def bind_tools(self, tools, **kwargs):
        names = {getattr(t, "name", None) or t["function"]["name"] for t in tools}
        return _DeterministicHostelModel(names, loop_target=self.loop_target)

    def invoke(self, messages, *args, **kwargs):
        last = messages[-1]
        if self.loop_target == "booking":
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

        if self.loop_target == "kitchen":
            if "get_menu_and_hours" in self.tool_names:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "get_menu_and_hours", "args": {}, "id": "kloop1", "type": "tool_call"}],
                )
            if "ask_kitchen_specialist" in self.tool_names:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "ask_kitchen_specialist",
                            "args": {"request": "Check menu"},
                            "id": "kloop2",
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
            if text.strip() in {"order food", "handle my booking"}:
                return AIMessage(content="Could you clarify what specific item you'd like to order or whether you want check-in or checkout?")
            if "breakfast" in text and "check out" in text:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "ask_booking_specialist", "args": {"request": "Check guest booking checkout."}, "id": "c_b", "type": "tool_call"},
                        {"name": "ask_kitchen_specialist", "args": {"request": "Check breakfast hours and menu."}, "id": "c_k", "type": "tool_call"},
                    ],
                )
            if any(k in text for k in ("veg sandwich", "avocado croissant", "coffee", "kitchen", "menu")):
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
            if "avocado croissant" in text:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "place_kitchen_order",
                            "args": {
                                "items": [{"item_name": "Avocado Croissant", "quantity": 1}],
                            },
                            "id": "k_oos",
                            "type": "tool_call",
                        }
                    ],
                )
            if "order a coffee" in text:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "place_kitchen_order",
                            "args": {"items": [{"item_name": "Coffee", "quantity": 1}]},
                            "id": "k_closed",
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

    # Cross-room access blocked by GuestContext without leaking room 204 data
    r6 = service.send(thread_id, "G105", "305", "Show me the booking for room 204.")
    assert "not_authorized" in r6["answer"]
    assert "305" in r6["answer"]
    assert "Priya Nair" not in r6["answer"]
    assert "2026-12-09" not in r6["answer"]

    # Short-term memory keeps all turns on same thread
    history = service.store.list_messages(thread_id, "G105")
    assert len(history) == 4


def test_ambiguous_clarification_and_domain_error_paths_through_service(mcp_service) -> None:
    db = mcp_service.settings.memory_db_path
    agent = build_hostel_system(
        mcp_service.settings,
        model=_DeterministicHostelModel(),
        checkpointer=create_checkpointer(db),
    )
    service = ConciergeService(agent, ConversationStore(db))

    # Ambiguous request asks for clarification without touching tools
    t_ambig = service.start_conversation("G105", "305")
    ambig = service.send(t_ambig, "G105", "305", "Order food", demo_clock="20:00")
    assert ambig["pending_approval"] is False
    assert ambig["tool_names"] == []
    assert "clarify" in ambig["answer"].lower()

    # Kitchen closed refusal end-to-end (approve -> MCP rejects cleanly)
    t_closed = service.start_conversation("G105", "305")
    p_closed = service.send(t_closed, "G105", "305", "Order a coffee", demo_clock="23:45")
    assert p_closed["pending_approval"] is True
    res_closed = service.resume(t_closed, "G105", "305", "approve", demo_clock="23:45")
    assert "closed" in res_closed["answer"].lower()

    # Out-of-stock refusal end-to-end without mutating stock
    t_oos = service.start_conversation("G105", "305")
    p_oos = service.send(t_oos, "G105", "305", "Order an Avocado Croissant", demo_clock="20:00")
    assert p_oos["pending_approval"] is True
    res_oos = service.resume(t_oos, "G105", "305", "approve", demo_clock="20:00")
    assert "out of stock" in res_oos["answer"].lower()
    assert mcp_service.repository._menu["M06"].stock == 0

    # Booking not found end-to-end
    t_nf = service.start_conversation("G999", "999")
    res_nf = service.send(t_nf, "G999", "999", "When is my checkout?")
    assert "not_found" in res_nf["answer"]


def test_model_and_tool_call_limits_stop_runaway_loop(mcp_service) -> None:
    db = mcp_service.settings.memory_db_path
    tight_settings = replace(mcp_service.settings, max_model_steps=3, max_specialist_calls=1, max_tool_calls=1)

    booking_agent = build_hostel_system(
        tight_settings,
        model=_DeterministicHostelModel(loop_target="booking"),
        checkpointer=create_checkpointer(db),
    )
    booking_svc = ConciergeService(booking_agent, ConversationStore(db))
    t_b = booking_svc.start_conversation("G105", "305")
    turn_b = booking_svc.send(t_b, "G105", "305", "Keep checking my booking forever")
    assert turn_b["pending_approval"] is False
    assert "limit" in turn_b["answer"].lower()
    assert any(ev["kind"] == "limit" for ev in turn_b["traces"])

    kitchen_agent = build_hostel_system(
        tight_settings,
        model=_DeterministicHostelModel(loop_target="kitchen"),
        checkpointer=create_checkpointer(db),
    )
    kitchen_svc = ConciergeService(kitchen_agent, ConversationStore(db))
    t_k = kitchen_svc.start_conversation("G105", "305")
    turn_k = kitchen_svc.send(t_k, "G105", "305", "Keep checking menu forever")
    assert turn_k["pending_approval"] is False
    assert "limit" in turn_k["answer"].lower()
    assert any(ev["kind"] == "limit" for ev in turn_k["traces"])


def test_booking_agent_defaults_to_fail_closed_hitl_policy(mcp_service) -> None:
    from domain import GuestContext

    tools = load_hostel_tools(mcp_service.mcp_url, mcp_service.settings.mcp_secret)
    booking_tools = select_allowed_tools(tools, BOOKING_TOOL_NAMES)
    agent = build_booking_agent(_DeterministicHostelModel(), booking_tools, "2026-12-06", approval_policy=None)
    out = agent.invoke(
        {"messages": [{"role": "user", "content": "check me out now"}]},
        context=GuestContext(guest_id="G105", room="305"),
    )
    assert out.get("__interrupt__")
