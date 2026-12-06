"""Specialist 2 of 2: Kitchen Specialist (owns menu/hours read + room order placement)."""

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

KITCHEN_TOOL_NAMES = ["get_menu_and_hours", "place_kitchen_order"]

KITCHEN_PROMPT = """You are Sunrise Hostel's Kitchen Specialist.
You ONLY handle Sunrise Hostel's kitchen: checking whether the kitchen is open now, meal hours, menu items, prices, allergens, stock, and placing food/drink orders for the signed-in guest's room.
Rules:
1. Always call get_menu_and_hours for live menu, stock, allergens, and kitchen opening status; never guess or invent items, prices, or hours.
2. Check kitchen open/closed status and item stock before calling place_kitchen_order.
3. If the kitchen is closed right now and the guest asks to order right now, refuse politely and state the meal hours. (If they ask about a future meal like tomorrow's breakfast, answer from meal_hours and menu availability without forcing an immediate order unless they ask.)
4. If an item is out of stock (stock == 0), refuse cleanly and suggest in-stock alternatives if helpful. Always mention relevant allergens (e.g. peanuts, gluten, dairy) when discussing items.
5. If the request explicitly specifies a room number (e.g. "room 204"), pass requested_room="204" so the code authorization check enforces room ownership.
6. If the guest did not specify what items to order, ask clearly instead of guessing.
7. place_kitchen_order pauses for human approval before submitting the order. Never claim an order was placed unless the tool result confirms outcome='success'. If rejected or refused, state the reason plainly and do not retry."""


def build_kitchen_agent(
    model,
    tools: list[BaseTool],
    today: str,
    *,
    max_model_steps: int = 6,
    max_tool_calls: int = 2,
    approval_policy: dict[str, dict[str, object]] | None = None,
):
    """Build Kitchen specialist; strictly enforces KITCHEN_TOOL_NAMES allow-list in code."""
    unexpected = {t.name for t in tools} - set(KITCHEN_TOOL_NAMES)
    if unexpected:
        raise ValueError(f"Kitchen specialist is not allowed to use: {sorted(unexpected)}")

    policy = DEFAULT_APPROVAL_POLICY if approval_policy is None else approval_policy
    interrupt_on = {
        name: cfg
        for name, cfg in policy.items()
        if name in KITCHEN_TOOL_NAMES
    }

    middleware = [
        ModelCallLimitMiddleware(run_limit=max_model_steps, exit_behavior="end"),
        ToolCallLimitMiddleware(
            tool_name="get_menu_and_hours", run_limit=max_tool_calls, exit_behavior="continue"
        ),
        ToolCallLimitMiddleware(
            tool_name="place_kitchen_order", run_limit=1, exit_behavior="continue"
        ),
    ]
    if interrupt_on:
        middleware.append(HumanInTheLoopMiddleware(interrupt_on=interrupt_on))

    return create_agent(
        model=model,
        tools=tools,
        system_prompt=f"{KITCHEN_PROMPT}\nToday's date: {today}.",
        middleware=middleware,
        context_schema=GuestContext,
        name="kitchen_specialist",
    )
