"""Runs Sunrise Hostel Concierge turns with HITL pause/resume, short-term memory, and trace logs."""

from __future__ import annotations

import json
from typing import Any, NotRequired, TypedDict

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command

from domain import GuestContext, TraceEvent
from memory.store import ConversationStore
from tools.trace_collector import collect_turn_traces

FALLBACK_ANSWER = "I could not complete that request. Please try again."
AWAITING_APPROVAL = (
    "Approval required before running this action. Review the proposed details and Approve, Edit, or Reject."
)


class ApprovalDecision(TypedDict):
    interrupt_id: str
    action_index: int
    decision: str
    edited_args: NotRequired[dict[str, Any]]
    reason: NotRequired[str]


def content_as_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            str(part["text"])
            for part in content
            if isinstance(part, dict) and part.get("type") == "text" and part.get("text")
        ]
        return "\n".join(parts) if parts else json.dumps(content, ensure_ascii=False, default=str)
    return str(content)


class ConciergeService:
    def __init__(self, agent: Any, store: ConversationStore) -> None:
        self.agent = agent
        self.store = store

    def start_conversation(self, guest_id: str, room: str) -> str:
        return self.store.create_conversation(guest_id, room)

    def send(
        self,
        thread_id: str,
        guest_id: str,
        room: str,
        prompt: str,
        *,
        demo_clock: str | None = None,
    ) -> dict[str, Any]:
        self.store.get_conversation(thread_id, guest_id)
        self.store.add_message(thread_id, guest_id, "user", prompt)
        ctx = GuestContext(guest_id=guest_id, room=room, demo_clock=demo_clock)
        try:
            with collect_turn_traces() as traces:
                result = self.agent.invoke(
                    {"messages": [HumanMessage(content=prompt)]},
                    config={"configurable": {"thread_id": thread_id}},
                    context=ctx,
                )
        except Exception as exc:
            self.store.add_message(
                thread_id,
                guest_id,
                "assistant",
                f"Request failed: {exc}",
            )
            raise
        return self._finish(thread_id, guest_id, result, traces)

    def pending_approvals(self, thread_id: str, guest_id: str) -> list[dict[str, Any]]:
        self.store.get_conversation(thread_id, guest_id)
        state = self.agent.get_state({"configurable": {"thread_id": thread_id}})
        return [
            {**request, "interrupt_id": interrupt.id, "action_index": index}
            for interrupt in state.interrupts
            for index, request in enumerate(interrupt.value.get("action_requests", []))
        ]

    def resume(
        self,
        thread_id: str,
        guest_id: str,
        room: str,
        decision: str,
        *,
        edited_args: dict[str, Any] | None = None,
        reason: str = "",
        demo_clock: str | None = None,
    ) -> dict[str, Any]:
        pending = self.pending_approvals(thread_id, guest_id)
        if not pending:
            raise ValueError("There is no pending approval for this conversation.")
        if len(pending) != 1:
            raise ValueError("Provide a separate decision for every pending action.")
        return self.resume_approvals(
            thread_id,
            guest_id,
            room,
            [
                {
                    "interrupt_id": pending[0]["interrupt_id"],
                    "action_index": pending[0]["action_index"],
                    "decision": decision,
                    "edited_args": edited_args if edited_args is not None else {},
                    "reason": reason,
                }
            ],
            demo_clock=demo_clock,
        )

    def resume_approvals(
        self,
        thread_id: str,
        guest_id: str,
        room: str,
        decisions: list[ApprovalDecision],
        *,
        demo_clock: str | None = None,
    ) -> dict[str, Any]:
        pending = self.pending_approvals(thread_id, guest_id)
        if not pending:
            raise ValueError("There is no pending approval for this conversation.")

        by_action = {
            (d["interrupt_id"], d["action_index"]): d
            for d in decisions
        }
        expected = {(a["interrupt_id"], a["action_index"]) for a in pending}
        if len(by_action) != len(decisions) or set(by_action) != expected:
            raise ValueError("Provide exactly one decision for every pending action.")

        resume_map: dict[str, Any] = {}
        resume_events: list[TraceEvent] = []
        for action in pending:
            resp = by_action[(action["interrupt_id"], action["action_index"])]
            choice = resp["decision"]
            if choice == "approve":
                payload: dict[str, Any] = {"type": "approve"}
            elif choice == "edit":
                if "edited_args" not in resp:
                    raise ValueError("edited_args is required for an edit decision.")
                payload = {
                    "type": "edit",
                    "edited_action": {"name": action["name"], "args": resp["edited_args"]},
                }
            elif choice == "reject":
                payload = {
                    "type": "reject",
                    "message": resp.get("reason") or "The guest rejected this action.",
                }
            else:
                raise ValueError(f"Unknown decision: {choice}")
            interrupt_resp = resume_map.setdefault(action["interrupt_id"], {"decisions": []})
            interrupt_resp["decisions"].append(payload)
            resume_events.append(
                TraceEvent(
                    agent="human_approver",
                    kind="approval_resume",
                    name=str(action["name"]),
                    args=resp.get("edited_args") or action.get("args") or {},
                    output=f"Human decision: {choice}",
                )
            )

        ctx = GuestContext(guest_id=guest_id, room=room, demo_clock=demo_clock)
        with collect_turn_traces() as traces:
            result = self.agent.invoke(
                Command(resume=resume_map),
                config={"configurable": {"thread_id": thread_id}},
                context=ctx,
            )
        combined = [*resume_events, *traces]
        return self._finish(thread_id, guest_id, result, combined)

    def _finish(
        self,
        thread_id: str,
        guest_id: str,
        result: dict[str, Any],
        traces: list[TraceEvent],
    ) -> dict[str, Any]:
        messages = list(result["messages"])
        last_human = max(
            (i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1
        )
        turn = messages[last_human + 1 :]
        tool_names = [
            call["name"] for m in turn if isinstance(m, AIMessage) for call in m.tool_calls
        ]

        interrupts = result.get("__interrupt__") or []
        pending_actions: list[dict[str, Any]] = []
        for intr in interrupts:
            val = getattr(intr, "value", intr)
            if isinstance(val, dict):
                for idx, req in enumerate(val.get("action_requests", [])):
                    item = {**req, "interrupt_id": getattr(intr, "id", ""), "action_index": idx}
                    pending_actions.append(item)
                    traces.append(
                        TraceEvent(
                            agent="hitl_middleware",
                            kind="approval_pause",
                            name=str(req.get("name", "unknown")),
                            args=dict(req.get("args", {})),
                            output="Paused graph for human approval",
                        )
                    )

        for m in turn:
            text_val = content_as_text(getattr(m, "content", ""))
            low = text_val.lower()
            if "call limit" in low and ("exceeded" in low or "reached" in low):
                traces.append(
                    TraceEvent(
                        agent="orchestrator",
                        kind="limit",
                        name="call_limit",
                        args={},
                        output=text_val[:300],
                    )
                )

        final = turn[-1] if turn else None
        answer = ""
        if interrupts:
            answer = AWAITING_APPROVAL
        elif isinstance(final, AIMessage) and not final.tool_calls:
            answer = content_as_text(final.content)
        answer = answer or FALLBACK_ANSWER

        serialized_traces = [t.model_dump() for t in traces]
        message_id = self.store.add_message(
            thread_id,
            guest_id,
            "assistant",
            answer,
            tool_names=tool_names,
            traces=serialized_traces,
        )
        return {
            "answer": answer,
            "message_id": message_id,
            "tool_names": tool_names,
            "pending_approval": bool(interrupts),
            "pending_actions": pending_actions,
            "traces": serialized_traces,
        }
