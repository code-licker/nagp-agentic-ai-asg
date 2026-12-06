"""Wires MCP tools, allow-listed specialists, limits, HITL middleware, and Orchestrator."""

from __future__ import annotations

from datetime import date

from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain_core.tools import BaseTool
from langchain_google_genai import ChatGoogleGenerativeAI

from agents.booking_agent import BOOKING_TOOL_NAMES, build_booking_agent
from agents.kitchen_agent import KITCHEN_TOOL_NAMES, build_kitchen_agent
from agents.orchestrator_agent import build_orchestrator_agent
from config import AppSettings
from tools.mcp_client import load_hostel_tools


def select_allowed_tools(tools: list[BaseTool], allowed_names: list[str]) -> list[BaseTool]:
    """Select only the explicitly allow-listed tools; fail loudly if MCP omits one."""
    by_name = {t.name: t for t in tools}
    missing = [name for name in allowed_names if name not in by_name]
    if missing:
        raise ValueError(f"MCP server is missing expected tools: {missing}")
    return [by_name[name] for name in allowed_names]


def _make_gemini_model(model_name: str, api_key: str):
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set.")
    return ChatGoogleGenerativeAI(
        model=model_name,
        google_api_key=api_key,
        temperature=0,
    )


def build_hostel_system(
    settings: AppSettings,
    *,
    model=None,
    tools: list[BaseTool] | None = None,
    checkpointer=None,
    today: str | None = None,
):
    """Build the complete Sunrise Hostel multi-agent graph."""
    mcp_tools = tools if tools is not None else load_hostel_tools(settings.mcp_url, settings.mcp_secret)
    orchestrator_llm = model or _make_gemini_model(settings.orchestrator_model, settings.gemini_api_key)
    specialist_llm = model or _make_gemini_model(settings.specialist_model, settings.gemini_api_key)
    current_date = today or date.today().isoformat()

    booking_agent = build_booking_agent(
        specialist_llm,
        select_allowed_tools(mcp_tools, BOOKING_TOOL_NAMES),
        current_date,
        max_model_steps=settings.max_model_steps,
        max_tool_calls=settings.max_tool_calls,
        approval_policy=settings.approval_policy,
    )
    kitchen_agent = build_kitchen_agent(
        specialist_llm,
        select_allowed_tools(mcp_tools, KITCHEN_TOOL_NAMES),
        current_date,
        max_model_steps=settings.max_model_steps,
        max_tool_calls=settings.max_tool_calls,
        approval_policy=settings.approval_policy,
    )

    orchestrator_middleware = [
        ModelCallLimitMiddleware(run_limit=settings.max_model_steps, exit_behavior="end"),
        ToolCallLimitMiddleware(
            tool_name="ask_booking_specialist",
            run_limit=settings.max_specialist_calls,
            exit_behavior="continue",
        ),
        ToolCallLimitMiddleware(
            tool_name="ask_kitchen_specialist",
            run_limit=settings.max_specialist_calls,
            exit_behavior="continue",
        ),
    ]

    return build_orchestrator_agent(
        orchestrator_llm,
        booking_agent=booking_agent,
        kitchen_agent=kitchen_agent,
        middleware=orchestrator_middleware,
        checkpointer=checkpointer,
        today=current_date,
    )
