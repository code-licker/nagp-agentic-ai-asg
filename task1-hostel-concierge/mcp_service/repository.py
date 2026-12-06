"""Thread-safe JSON-backed repository for Sunrise Hostel bookings, menu, and kitchen orders."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import threading
from zoneinfo import ZoneInfo

from .auth import AuthenticatedCaller
from .domain import (
    CheckAction,
    GuestBooking,
    MealWindow,
    MenuItem,
    OrderLineInput,
    OrderLineResult,
    ToolResponse,
)


class HostelRepository:
    """Owns hostel mock data in memory (seeded from JSON files) with strict boundary checks."""

    def __init__(self, data_dir: Path, default_clock: str | None = None) -> None:
        self.data_dir = Path(data_dir)
        self.default_clock = default_clock
        self._lock = threading.RLock()
        self._guests: dict[str, GuestBooking] = {}
        self._menu: dict[str, MenuItem] = {}
        self._meals: list[MealWindow] = []
        self._timezone: str = "UTC"
        self._orders: list[dict[str, object]] = []
        self._idempotency: dict[tuple[str, str], ToolResponse] = {}
        self._order_seq = 1000
        self.reload()

    def reload(self) -> None:
        """Reset all in-memory state from the plain JSON files in `data_dir`."""
        with self._lock:
            guests_raw = json.loads((self.data_dir / "guests.json").read_text(encoding="utf-8"))
            menu_raw = json.loads((self.data_dir / "menu.json").read_text(encoding="utf-8"))
            hours_raw = json.loads((self.data_dir / "kitchen_hours.json").read_text(encoding="utf-8"))

            self._guests = {
                item["id"].upper(): GuestBooking.model_validate(item) for item in guests_raw
            }
            self._menu = {
                item["id"].upper(): MenuItem.model_validate(item) for item in menu_raw
            }
            self._timezone = str(hours_raw.get("timezone", "UTC"))
            self._meals = [MealWindow.model_validate(m) for m in hours_raw.get("meals", [])]
            self._orders.clear()
            self._idempotency.clear()
            self._order_seq = 1000

    def _current_hhmm(self, clock_override: str | None = None) -> str:
        override = clock_override or self.default_clock
        if override:
            return override
        try:
            tz = ZoneInfo(self._timezone)
            return datetime.now(tz).strftime("%H:%M")
        except Exception:
            return datetime.now(timezone.utc).strftime("%H:%M")

    def _kitchen_status(self, clock_override: str | None = None) -> dict[str, object]:
        now_hhmm = self._current_hhmm(clock_override)
        current_meal: str | None = None
        for window in self._meals:
            if window.open <= now_hhmm <= window.close:
                current_meal = window.meal
                break
        next_meal = next((w for w in self._meals if w.open > now_hhmm), self._meals[0] if self._meals else None)
        return {
            "is_open": current_meal is not None,
            "current_time": now_hhmm,
            "timezone": self._timezone,
            "current_meal": current_meal,
            "next_meal": next_meal.model_dump() if next_meal else None,
            "meal_hours": [w.model_dump() for w in self._meals],
        }

    @staticmethod
    def _normalize_room(room: str | None) -> str | None:
        if room is None:
            return None
        cleaned = room.strip().lower().removeprefix("room").strip()
        return cleaned or None

    def _check_room_access(self, caller: AuthenticatedCaller, requested_room: str | None) -> ToolResponse | None:
        req = self._normalize_room(requested_room)
        trusted = self._normalize_room(caller.room)
        if req is not None and trusted is not None and req != trusted:
            return ToolResponse(
                outcome="not_authorized",
                detail=(
                    f"Access denied: your authenticated session is scoped to room {caller.room}. "
                    f"You are not authorized to access or act on room {requested_room}."
                ),
                data={"authenticated_room": caller.room, "requested_room": requested_room},
            )
        return None

    def get_my_booking(
        self, caller: AuthenticatedCaller, requested_room: str | None = None
    ) -> ToolResponse:
        with self._lock:
            denied = self._check_room_access(caller, requested_room)
            if denied is not None:
                return denied

            guest = self._guests.get(caller.subject)
            if guest is None or (caller.room and guest.room != caller.room):
                return ToolResponse(
                    outcome="not_found",
                    detail=f"No booking found for guest '{caller.subject}' in room '{caller.room}'.",
                )
            return ToolResponse(
                outcome="success",
                detail=f"Booking found for {guest.name} in room {guest.room} ({guest.status}).",
                data={"booking": guest.model_dump()},
            )

    def request_check_in_out(
        self,
        caller: AuthenticatedCaller,
        action: CheckAction,
        scheduled_time: str = "",
        requested_room: str | None = None,
        *,
        idempotency_key: str,
    ) -> ToolResponse:
        with self._lock:
            cache_key = (caller.subject, idempotency_key)
            if cache_key in self._idempotency:
                return self._idempotency[cache_key]

            denied = self._check_room_access(caller, requested_room)
            if denied is not None:
                return denied

            guest = self._guests.get(caller.subject)
            if guest is None or (caller.room and guest.room != caller.room):
                return ToolResponse(
                    outcome="not_found",
                    detail=f"No booking found for guest '{caller.subject}' in room '{caller.room}'.",
                )

            when = scheduled_time.strip()
            if action == "check_in":
                if guest.status == "checked-in":
                    return ToolResponse(
                        outcome="rejected",
                        detail=f"Cannot check in: {guest.name} (room {guest.room}) is already checked-in.",
                        data={"booking": guest.model_dump()},
                    )
                if guest.status == "checked-out":
                    return ToolResponse(
                        outcome="rejected",
                        detail=f"Cannot check in: booking for room {guest.room} is already checked-out.",
                        data={"booking": guest.model_dump()},
                    )
                new_status = "checked-in" if not when or when.lower() == "now" else guest.status
                updated = guest.model_copy(
                    update={
                        "status": new_status,
                        "scheduled_action": f"check_in ({when})" if when else "checked-in now",
                    }
                )
                msg = (
                    f"Checked in {updated.name} to room {updated.room}."
                    if new_status == "checked-in"
                    else f"Check-in scheduled for room {updated.room} at {when}."
                )
            else:  # check_out
                if guest.status == "booked":
                    return ToolResponse(
                        outcome="rejected",
                        detail=f"Cannot check out: guest in room {guest.room} has status 'booked' and has not checked in yet.",
                        data={"booking": guest.model_dump()},
                    )
                if guest.status == "checked-out":
                    return ToolResponse(
                        outcome="rejected",
                        detail=f"Cannot check out: guest in room {guest.room} has already checked out.",
                        data={"booking": guest.model_dump()},
                    )
                is_immediate = not when or when.lower() in {"now", "immediately"}
                new_status = "checked-out" if is_immediate else "checked-in"
                updated = guest.model_copy(
                    update={
                        "status": new_status,
                        "scheduled_action": f"check_out ({when})" if when else "checked-out now",
                    }
                )
                msg = (
                    f"Checked out {updated.name} from room {updated.room}."
                    if is_immediate
                    else f"Checkout scheduled for {updated.name} (room {updated.room}) at {when}."
                )

            self._guests[caller.subject] = updated
            response = ToolResponse(
                outcome="success",
                detail=msg,
                data={"booking": updated.model_dump()},
            )
            self._idempotency[cache_key] = response
            return response

    def get_menu_and_hours(self, clock_override: str | None = None) -> ToolResponse:
        with self._lock:
            status = self._kitchen_status(clock_override)
            items = [
                {**item.model_dump(), "in_stock": item.stock > 0}
                for item in self._menu.values()
            ]
            open_str = (
                f"Kitchen is OPEN ({status['current_meal']} service, time {status['current_time']} {status['timezone']})."
                if status["is_open"]
                else f"Kitchen is CLOSED right now (time {status['current_time']} {status['timezone']})."
            )
            return ToolResponse(
                outcome="success",
                detail=open_str,
                data={**status, "menu": items},
            )

    def _find_menu_item(self, query: str) -> MenuItem | None:
        cleaned = query.strip().lower()
        if cleaned.upper() in self._menu:
            return self._menu[cleaned.upper()]
        for item in self._menu.values():
            if item.name.lower() == cleaned:
                return item
        matches = [item for item in self._menu.values() if cleaned in item.name.lower()]
        return matches[0] if len(matches) == 1 else None

    def place_kitchen_order(
        self,
        caller: AuthenticatedCaller,
        items: list[OrderLineInput],
        delivery_note: str = "",
        requested_room: str | None = None,
        clock_override: str | None = None,
        *,
        idempotency_key: str,
    ) -> ToolResponse:
        with self._lock:
            cache_key = (caller.subject, idempotency_key)
            if cache_key in self._idempotency:
                return self._idempotency[cache_key]

            denied = self._check_room_access(caller, requested_room)
            if denied is not None:
                return denied

            guest = self._guests.get(caller.subject)
            if guest is None or (caller.room and guest.room != caller.room):
                return ToolResponse(
                    outcome="not_found",
                    detail=f"No booking found for guest '{caller.subject}' in room '{caller.room}'.",
                )
            if guest.status != "checked-in":
                return ToolResponse(
                    outcome="rejected",
                    detail=f"Kitchen room orders are only available for checked-in guests (your status is '{guest.status}').",
                )

            status = self._kitchen_status(clock_override)
            if not status["is_open"]:
                hours_summary = ", ".join(
                    f"{m['meal']} {m['open']}-{m['close']}" for m in status["meal_hours"]
                )
                return ToolResponse(
                    outcome="rejected",
                    detail=(
                        f"Order refused: the kitchen is currently closed (time {status['current_time']} "
                        f"{status['timezone']}). Serving hours: {hours_summary}."
                    ),
                    data=status,
                )

            if not items:
                return ToolResponse(
                    outcome="rejected",
                    detail="Order refused: please specify at least one menu item.",
                )

            resolved: list[tuple[MenuItem, int]] = []
            for req in items:
                menu_item = self._find_menu_item(req.item_name)
                if menu_item is None:
                    return ToolResponse(
                        outcome="not_found",
                        detail=f"Menu item '{req.item_name}' was not found on the Sunrise Hostel menu.",
                    )
                if menu_item.stock <= 0:
                    return ToolResponse(
                        outcome="rejected",
                        detail=f"Order refused: '{menu_item.name}' is currently out of stock (stock: 0).",
                    )
                if menu_item.stock < req.quantity:
                    return ToolResponse(
                        outcome="rejected",
                        detail=(
                            f"Order refused: requested {req.quantity}x '{menu_item.name}', "
                            f"but only {menu_item.stock} left in stock."
                        ),
                    )
                resolved.append((menu_item, req.quantity))

            lines: list[OrderLineResult] = []
            allergens: set[str] = set()
            total = 0
            for menu_item, qty in resolved:
                self._menu[menu_item.id] = menu_item.model_copy(update={"stock": menu_item.stock - qty})
                line_total = menu_item.price * qty
                total += line_total
                allergens.update(menu_item.allergens)
                lines.append(
                    OrderLineResult(
                        item_id=menu_item.id,
                        name=menu_item.name,
                        quantity=qty,
                        unit_price=menu_item.price,
                        line_total=line_total,
                        allergens=menu_item.allergens,
                    )
                )

            self._order_seq += 1
            order_id = f"ORD-{self._order_seq}"
            order_record: dict[str, object] = {
                "order_id": order_id,
                "guest_id": guest.id,
                "room": guest.room,
                "items": [line.model_dump() for line in lines],
                "total_price": total,
                "allergens": sorted(allergens),
                "delivery_note": delivery_note.strip(),
                "meal_service": status["current_meal"],
            }
            self._orders.append(order_record)
            response = ToolResponse(
                outcome="success",
                detail=f"Order {order_id} confirmed for room {guest.room}. Total: INR {total}.",
                data={"order": order_record},
            )
            self._idempotency[cache_key] = response
            return response

    def list_orders_for_guest(self, guest_id: str) -> list[dict[str, object]]:
        with self._lock:
            return [o for o in self._orders if o["guest_id"] == guest_id.upper()]

    def list_all_guests_public(self) -> list[dict[str, object]]:
        """Used only by the UI switcher to list demo identities (never exposed to the LLM)."""
        with self._lock:
            return [g.model_dump() for g in self._guests.values()]
