"""Specialist 1 of 2: Booking Specialist (owns booking read + check-in/checkout)."""

from __future__ import annotations

from langchain.agents import create_agent
from langchain.agents.middleware import (
    HumanInTheLoopMiddleware,
    ModelCallLimitMiddleware,
    ToolCallLimitMiddleware,
)
from langchain_core.tools import BaseTool

from config import DEFAULT_APPROVAL_POLICY
from domain import GuestContext

BOOKING_TOOL_NAMES = ["get_my_booking", "request_check_in_out"]

BOOKING_PROMPT = """You are Sunrise Hostel's Booking Specialist.
You ONLY handle guest bookings: checking the signed-in guest's room, dates, and status, and submitting check-in or checkout requests.
Rules:
1. Always use tools for facts; never invent booking details.
2. The application already authenticates the logged-in guest via trusted runtime context. Never ask the guest for their ID or room number.
3. If the request explicitly names a specific room number (for example "room 204"), pass requested_room="204" to the tool so the authorization boundary checks it in code.
4. For check-in or checkout:
   - If whether the guest wants check-in or check-out is unclear, ask briefly instead of guessing.
   - Always check the guest's current booking status with get_my_booking first before calling request_check_in_out, so invalid state transitions are caught cleanly before requesting approval.
   - request_check_in_out pauses for human approval before modifying the booking. Never claim check-in or checkout succeeded unless the tool result explicitly confirms outcome='success'. If rejected or refused, relay the exact reason plainly and do not retry.
5. If a request is outside bookings (e.g. menu or weather), say so briefly."""


def build_booking_agent(
    model,
    tools: list[BaseTool],
    today: str,
    *,
    max_model_steps: int = 6,
    max_tool_calls: int = 2,
    approval_policy: dict[str, dict[str, object]] | None = None,
):
    """Build Booking specialist; strictly enforces BOOKING_TOOL_NAMES allow-list in code."""
    unexpected = {t.name for t in tools} - set(BOOKING_TOOL_NAMES)
    if unexpected:
        raise ValueError(f"Booking specialist is not allowed to use: {sorted(unexpected)}")

    policy = DEFAULT_APPROVAL_POLICY if approval_policy is None else approval_policy
    interrupt_on = {
        name: cfg
        for name, cfg in policy.items()
        if name in BOOKING_TOOL_NAMES
    }

    middleware = [
        ModelCallLimitMiddleware(run_limit=max_model_steps, exit_behavior="end"),
        ToolCallLimitMiddleware(
            tool_name="get_my_booking", run_limit=max_tool_calls, exit_behavior="continue"
        ),
        ToolCallLimitMiddleware(
            tool_name="request_check_in_out", run_limit=1, exit_behavior="continue"
        ),
    ]
    if interrupt_on:
        middleware.append(HumanInTheLoopMiddleware(interrupt_on=interrupt_on))

    return create_agent(
        model=model,
        tools=tools,
        system_prompt=f"{BOOKING_PROMPT}\nToday's date: {today}.",
        middleware=middleware,
        context_schema=GuestContext,
        name="booking_specialist",
    )
