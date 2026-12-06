"""Environment-backed configuration and tool approval policy."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path

from dotenv import load_dotenv

APP_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = APP_DIR.parent
DEFAULT_MEMORY_DB = REPO_ROOT / ".data" / "hostel_concierge.sqlite3"
DEFAULT_MCP_URL = "http://127.0.0.1:9000/mcp"

# Approval middleware configuration for write actions.
DEFAULT_APPROVAL_POLICY: dict[str, dict[str, object]] = {
    "request_check_in_out": {
        "allowed_decisions": ["approve", "edit", "reject"],
        "description": "Review the proposed check-in or checkout request before modifying the booking.",
    },
    "place_kitchen_order": {
        "allowed_decisions": ["approve", "edit", "reject"],
        "description": "Review the proposed room kitchen order before placing it and deducting stock.",
    },
}


@dataclass(frozen=True)
class AppSettings:
    gemini_api_key: str
    orchestrator_model: str
    specialist_model: str
    mcp_url: str
    mcp_secret: str
    demo_guest_id: str
    demo_room: str
    max_model_steps: int
    max_specialist_calls: int
    max_tool_calls: int
    memory_db_path: Path = DEFAULT_MEMORY_DB
    demo_clock_time: str | None = None
    approval_policy: dict[str, dict[str, object]] = field(
        default_factory=lambda: dict(DEFAULT_APPROVAL_POLICY)
    )


def get_app_settings() -> AppSettings:
    load_dotenv(REPO_ROOT / ".env")
    default_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    return AppSettings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        orchestrator_model=os.getenv("ORCHESTRATOR_MODEL", default_model).strip() or default_model,
        specialist_model=os.getenv("SPECIALIST_MODEL", default_model).strip() or default_model,
        mcp_url=(os.getenv("HOSTEL_MCP_URL") or DEFAULT_MCP_URL).strip(),
        mcp_secret=os.getenv("HOSTEL_MCP_SECRET", "").strip(),
        demo_guest_id=os.getenv("HOSTEL_DEMO_GUEST_ID", "G105").strip().upper(),
        demo_room=os.getenv("HOSTEL_DEMO_ROOM", "305").strip(),
        max_model_steps=max(1, int(os.getenv("HOSTEL_MAX_MODEL_STEPS", "6"))),
        max_specialist_calls=max(1, int(os.getenv("HOSTEL_MAX_SPECIALIST_CALLS", "2"))),
        max_tool_calls=max(1, int(os.getenv("HOSTEL_MAX_TOOL_CALLS", "2"))),
        memory_db_path=Path(
            os.getenv("HOSTEL_MEMORY_DB_PATH", str(DEFAULT_MEMORY_DB))
        ).expanduser(),
        demo_clock_time=os.getenv("HOSTEL_DEMO_CLOCK_TIME", "").strip() or None,
    )
