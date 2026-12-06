"""Context-local collector for capturing delegations and MCP tool calls per turn."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from domain import TraceEvent

_ACTIVE_TRACE: ContextVar[list[TraceEvent] | None] = ContextVar("active_trace", default=None)


@contextmanager
def collect_turn_traces() -> Iterator[list[TraceEvent]]:
    events: list[TraceEvent] = []
    token = _ACTIVE_TRACE.set(events)
    try:
        yield events
    finally:
        _ACTIVE_TRACE.reset(token)


def record_trace(event: TraceEvent) -> None:
    events = _ACTIVE_TRACE.get()
    if events is not None:
        events.append(event)
