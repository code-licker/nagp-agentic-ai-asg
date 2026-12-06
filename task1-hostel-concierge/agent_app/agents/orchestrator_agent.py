"""Orchestrator Agent: owns conversation history, has NO business tools, delegates to specialists."""

from __future__ import annotations

import time

from langchain.agents import create_agent
from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, tool

from domain import GuestContext, TraceEvent
from tools.trace_collector import record_trace

ORCHESTRATOR_PROMPT = """You are the Sunrise Hostel Concierge Orchestrator.
You are the ONLY agent the guest talks to, and you have NO business tools of your own.
Your job is to delegate requests to the two specialist tools:
- ask_booking_specialist: room number, check-in/checkout dates, booking status, check-in/checkout requests.
- ask_kitchen_specialist: menu items, prices, allergens, stock, kitchen open/closed hours, and placing room food/drink orders.

Rules:
1. Always delegate booking or kitchen questions to the appropriate specialist; never answer hostel facts from memory.
2. If a request spans BOTH booking and kitchen (for example checkout timing and breakfast readiness), call BOTH specialists and combine their answers into one clear, helpful reply.
3. Specialists do NOT see the chat history. Write each delegated request as a complete, self-contained instruction including relevant details from earlier turns (e.g. for follow-ups like "and what's on the menu?" after asking about kitchen hours).
4. The app already knows who the guest is via trusted runtime context. Never ask the guest for their guest ID or room number to prove identity. If the guest asks about a specific other room (e.g. "room 204"), forward that exact room number in the delegated instruction so the specialist/MCP authorization boundary enforces and logs the block.
5. Ask clarifying questions when a detail is missing (e.g., what items to order, or check-in vs checkout) instead of guessing.
6. Politely decline unrelated requests (such as weather, general trivia, or external bookings) by explaining you only help with Sunrise Hostel bookings and kitchen orders.
7. Report faithfully: never claim an action (check-in, checkout, order) happened unless the specialist confirms it. Relay any rejection or error plainly."""


def _message_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            str(part["text"])
            for part in content
            if isinstance(part, dict) and part.get("type") == "text" and part.get("text")
        ]
        return "\n".join(parts) if parts else str(content)
    return str(content)


def specialist_as_tool(agent, name: str, description: str) -> BaseTool:
    """Wrap a specialist LangGraph agent so the Orchestrator calls it like any other tool."""

    @tool(name, description=description)
    def delegate(request: str, runtime: ToolRuntime[GuestContext]) -> str:
        started = time.monotonic()
        result = agent.invoke(
            {"messages": [{"role": "user", "content": request}]},
            context=runtime.context,
        )
        elapsed_ms = int((time.monotonic() - started) * 1000)
        for msg in result.get("messages", []):
            msg_text = _message_text(getattr(msg, "content", ""))
            low = msg_text.lower()
            if "call limit" in low and ("exceeded" in low or "reached" in low):
                record_trace(
                    TraceEvent(
                        agent=name,
                        kind="limit",
                        name="call_limit",
                        args={},
                        output=msg_text[:300],
                    )
                )
        reply = _message_text(result["messages"][-1].content)
        record_trace(
            TraceEvent(
                agent="orchestrator",
                kind="delegation",
                name=name,
                args={"request": request},
                output=reply[:600],
                duration_ms=elapsed_ms,
            )
        )
        return reply

    return delegate


def build_orchestrator_agent(
    model,
    *,
    booking_agent,
    kitchen_agent,
    middleware: list,
    checkpointer,
    today: str,
):
    """Build the Orchestrator with ONLY specialist delegation tools and thread checkpointer."""
    delegates = [
        specialist_as_tool(
            booking_agent,
            "ask_booking_specialist",
            "Delegate a booking question or check-in/checkout request to the Booking Specialist. "
            "Provide a complete, self-contained instruction.",
        ),
        specialist_as_tool(
            kitchen_agent,
            "ask_kitchen_specialist",
            "Delegate a kitchen hours, menu, stock, allergen, or room food/drink order request to "
            "the Kitchen Specialist. Provide a complete, self-contained instruction.",
        ),
    ]
    return create_agent(
        model=model,
        tools=delegates,
        system_prompt=f"{ORCHESTRATOR_PROMPT}\nToday's date: {today}.",
        middleware=middleware,
        context_schema=GuestContext,
        checkpointer=checkpointer,
        name="hostel_orchestrator",
    )
