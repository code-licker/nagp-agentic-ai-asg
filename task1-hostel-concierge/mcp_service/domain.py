"""Typed domain models for the Sunrise Hostel MCP service."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

BookingStatus = Literal["booked", "checked-in", "checked-out"]
CheckAction = Literal["check_in", "check_out"]
OutcomeKind = Literal["success", "not_found", "not_authorized", "rejected", "error"]


class GuestBooking(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str
    room: str
    check_in_date: str
    checkout_date: str
    status: BookingStatus
    scheduled_action: str | None = None


class MenuItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str
    category: str
    price: int
    allergens: list[str]
    stock: int


class MealWindow(BaseModel):
    meal: str
    open: str
    close: str


class OrderLineInput(BaseModel):
    item_name: str = Field(..., min_length=1, max_length=100, description="Menu item name or ID (e.g. 'Veg Sandwich' or 'M01').")
    quantity: int = Field(default=1, ge=1, le=20, description="Quantity to order.")


class OrderLineResult(BaseModel):
    item_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int
    allergens: list[str]


class ToolResponse(BaseModel):
    outcome: OutcomeKind
    detail: str
    data: dict[str, object] = Field(default_factory=dict)
