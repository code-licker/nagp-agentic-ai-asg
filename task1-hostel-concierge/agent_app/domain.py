"""Typed domain contracts shared across orchestrator, specialists, MCP client, and Web UI."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field


@dataclass(frozen=True)
class GuestContext:
    """Trusted per-run context supplied by the app, never by the model or user chat."""

    guest_id: str
    room: str
    demo_clock: str | None = None


class TraceEvent(BaseModel):
    agent: str
    kind: Literal["delegation", "mcp_tool", "approval_pause", "approval_resume", "limit"]
    name: str
    args: dict[str, object] | str = Field(default_factory=dict)
    output: str = ""
    duration_ms: int = 0
