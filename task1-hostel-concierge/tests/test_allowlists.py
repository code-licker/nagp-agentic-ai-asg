"""Tests proving tool allow-lists are enforced in code for every specialist and orchestrator."""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage

from agents.booking_agent import BOOKING_TOOL_NAMES, build_booking_agent
from agents.builder import build_hostel_system, select_allowed_tools
from agents.kitchen_agent import KITCHEN_TOOL_NAMES, build_kitchen_agent
from tools.mcp_client import load_hostel_tools


class _DummyModel:
    def bind_tools(self, tools, **kwargs):
        return self

    def invoke(self, messages, *args, **kwargs):
        return AIMessage(content="ok")


def test_kitchen_specialist_cannot_receive_booking_tools(mcp_service) -> None:
    tools = load_hostel_tools(mcp_service.mcp_url, mcp_service.settings.mcp_secret)
    by_name = {t.name: t for t in tools}

    kitchen_plus_booking = [*select_allowed_tools(tools, KITCHEN_TOOL_NAMES), by_name["get_my_booking"]]
    with pytest.raises(ValueError, match="Kitchen specialist is not allowed to use"):
        build_kitchen_agent(_DummyModel(), kitchen_plus_booking, "2026-12-01")

    with pytest.raises(ValueError, match="Kitchen specialist is not allowed to use"):
        build_kitchen_agent(_DummyModel(), [by_name["request_check_in_out"]], "2026-12-01")


def test_booking_specialist_cannot_receive_kitchen_tools(mcp_service) -> None:
    tools = load_hostel_tools(mcp_service.mcp_url, mcp_service.settings.mcp_secret)
    by_name = {t.name: t for t in tools}

    booking_plus_kitchen = [*select_allowed_tools(tools, BOOKING_TOOL_NAMES), by_name["place_kitchen_order"]]
    with pytest.raises(ValueError, match="Booking specialist is not allowed to use"):
        build_booking_agent(_DummyModel(), booking_plus_kitchen, "2026-12-01")

    with pytest.raises(ValueError, match="Booking specialist is not allowed to use"):
        build_booking_agent(_DummyModel(), [by_name["get_menu_and_hours"]], "2026-12-01")


def test_orchestrator_has_only_specialist_tools_and_no_business_tools(mcp_service) -> None:
    captured_tool_names: list[set[str]] = []

    class _ToolCaptureModel:
        def bind_tools(self, tools, **kwargs):
            captured_tool_names.append({getattr(t, "name", str(t)) for t in tools})
            return self

        def invoke(self, messages, *args, **kwargs):
            return AIMessage(content="ok")

    graph = build_hostel_system(mcp_service.settings, model=_ToolCaptureModel())
    graph.invoke({"messages": [{"role": "user", "content": "hi"}]})

    assert {"ask_booking_specialist", "ask_kitchen_specialist"} in captured_tool_names
    for tool_set in captured_tool_names:
        assert not ({"get_my_booking", "place_kitchen_order"} & tool_set and "ask_booking_specialist" in tool_set)
