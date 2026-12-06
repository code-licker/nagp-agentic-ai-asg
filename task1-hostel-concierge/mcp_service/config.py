"""Configuration for the Sunrise Hostel FastMCP server."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = BASE_DIR / "mock-data"


@dataclass(frozen=True)
class McpSettings:
    host: str
    port: int
    jwt_secret: str
    data_dir: Path
    demo_clock_time: str | None = None


def get_mcp_settings() -> McpSettings:
    secret = os.getenv("HOSTEL_MCP_SECRET", "").strip()
    if not secret:
        raise RuntimeError("HOSTEL_MCP_SECRET must be configured for the MCP server.")
    clock = os.getenv("HOSTEL_DEMO_CLOCK_TIME", "").strip() or None
    return McpSettings(
        host=os.getenv("MCP_HOST", "0.0.0.0").strip(),
        port=int(os.getenv("MCP_PORT", "9000")),
        jwt_secret=secret,
        data_dir=Path(os.getenv("HOSTEL_DATA_DIR", str(DEFAULT_DATA_DIR))).expanduser(),
        demo_clock_time=clock,
    )
