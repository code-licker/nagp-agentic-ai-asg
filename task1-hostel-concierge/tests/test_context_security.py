"""Tests for GuestContext room isolation, MCP auth, and domain edge-case refusals."""

from __future__ import annotations

import httpx

from mcp_service.auth import AuthenticatedCaller
from mcp_service.domain import OrderLineInput


def test_mcp_rejects_unauthenticated_requests(mcp_service) -> None:
    resp = httpx.post(mcp_service.mcp_url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert resp.status_code == 401


def test_room_305_guest_cannot_access_room_204(mcp_service) -> None:
    caller = AuthenticatedCaller(subject="G105", room="305", role="guest")

    own = mcp_service.repository.get_my_booking(caller)
    assert own.outcome == "success"
    assert own.data["booking"]["room"] == "305"

    blocked_read = mcp_service.repository.get_my_booking(caller, requested_room="204")
    assert blocked_read.outcome == "not_authorized"
    assert "305" in blocked_read.detail and "204" in blocked_read.detail

    blocked_order = mcp_service.repository.place_kitchen_order(
        caller,
        [OrderLineInput(item_name="Coffee", quantity=1)],
        requested_room="204",
        clock_override="20:00",
        idempotency_key="k1",
    )
    assert blocked_order.outcome == "not_authorized"


def test_booking_state_transitions_and_kitchen_error_cases(mcp_service) -> None:
    checked_out_caller = AuthenticatedCaller(subject="G101", room="101", role="guest")
    booked_caller = AuthenticatedCaller(subject="G103", room="208", role="guest")
    active_caller = AuthenticatedCaller(subject="G105", room="305", role="guest")

    # Cannot check out a guest who is booked or already checked out
    assert (
        mcp_service.repository.request_check_in_out(
            booked_caller, "check_out", idempotency_key="t1"
        ).outcome
        == "rejected"
    )
    assert (
        mcp_service.repository.request_check_in_out(
            checked_out_caller, "check_in", idempotency_key="t2"
        ).outcome
        == "rejected"
    )

    # Kitchen closed refusal
    closed = mcp_service.repository.place_kitchen_order(
        active_caller,
        [OrderLineInput(item_name="Coffee", quantity=1)],
        clock_override="23:45",
        idempotency_key="t3",
    )
    assert closed.outcome == "rejected"
    assert "closed" in closed.detail.lower()

    # Out-of-stock item refusal (M06 Avocado Croissant has stock 0)
    oos = mcp_service.repository.place_kitchen_order(
        active_caller,
        [OrderLineInput(item_name="Avocado Croissant", quantity=1)],
        clock_override="20:00",
        idempotency_key="t4",
    )
    assert oos.outcome == "rejected"
    assert "out of stock" in oos.detail.lower()
