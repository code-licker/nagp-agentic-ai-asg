"""Shared fixtures spinning up the real Sunrise Hostel FastMCP server on a free local port."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import socket
import sys
import threading
import time

import httpx
import pytest
import uvicorn

TASK1_DIR = Path(__file__).resolve().parents[1]
AGENT_APP_DIR = TASK1_DIR / "agent_app"
for p in (str(TASK1_DIR), str(AGENT_APP_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from config import AppSettings, DEFAULT_APPROVAL_POLICY
from mcp_service.config import McpSettings
from mcp_service.repository import HostelRepository
from mcp_service.server import create_app


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@dataclass
class LiveMcpHandle:
    settings: AppSettings
    repository: HostelRepository
    mcp_url: str


@pytest.fixture()
def mcp_service(tmp_path: Path):
    port = _free_port()
    secret = "test-hostel-mcp-secret-32-chars-minimum!!"
    mcp_settings = McpSettings(
        host="127.0.0.1",
        port=port,
        jwt_secret=secret,
        data_dir=TASK1_DIR / "mock-data",
        demo_clock_time="20:00",
    )
    repo = HostelRepository(mcp_settings.data_dir, default_clock="20:00")
    asgi_app = create_app(mcp_settings, repo)

    config = uvicorn.Config(asgi_app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{base_url}/healthz", timeout=1.0)
            if r.status_code == 200:
                break
        except Exception:
            time.sleep(0.05)
    else:
        raise RuntimeError("MCP test server failed to start.")

    app_settings = AppSettings(
        gemini_api_key="fake-test-key",
        orchestrator_model="gemini-3.5-flash-lite",
        specialist_model="gemini-3.5-flash-lite",
        mcp_url=f"{base_url}/mcp",
        mcp_secret=secret,
        demo_guest_id="G105",
        demo_room="305",
        max_model_steps=6,
        max_specialist_calls=2,
        max_tool_calls=2,
        memory_db_path=tmp_path / "test_memory.sqlite3",
        demo_clock_time="20:00",
        approval_policy=dict(DEFAULT_APPROVAL_POLICY),
    )
    yield LiveMcpHandle(settings=app_settings, repository=repo, mcp_url=f"{base_url}/mcp")

    server.should_exit = True
    thread.join(timeout=3.0)
