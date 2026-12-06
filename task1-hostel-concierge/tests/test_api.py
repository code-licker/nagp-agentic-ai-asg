"""FastAPI HTTP tests for the Portal, Task 1 UI, and chat/resume API."""

from __future__ import annotations

from fastapi.testclient import TestClient

from agents.builder import build_hostel_system
from api import create_web_app
from memory.checkpointer import create_checkpointer
from memory.store import ConversationStore
from service import ConciergeService
from tests.test_hitl_and_limits import _DeterministicHostelModel


def test_portal_and_task1_api_endpoints(mcp_service) -> None:
    db = mcp_service.settings.memory_db_path
    agent = build_hostel_system(
        mcp_service.settings,
        model=_DeterministicHostelModel(),
        checkpointer=create_checkpointer(db),
    )
    service = ConciergeService(agent, ConversationStore(db))
    app = create_web_app(mcp_service.settings, service=service)
    client = TestClient(app)

    assert client.get("/healthz").status_code == 200
    assert "Sunrise Hostel Concierge" in client.get("/").text
    assert "Sample Prompts" in client.get("/task-1-hostel-concierge/").text

    sess = client.post("/task-1-hostel-concierge/api/session", json={})
    assert sess.status_code == 200
    thread_id = sess.json()["thread_id"]

    chat = client.post(
        "/task-1-hostel-concierge/api/chat",
        json={
            "thread_id": thread_id,
            "guest_id": "G105",
            "room": "305",
            "message": "Order a veg sandwich and a coffee to my room.",
            "demo_clock": "20:00",
        },
    )
    assert chat.status_code == 200
    body = chat.json()
    assert body["pending_approval"] is True
    pending = body["pending_actions"][0]

    resumed = client.post(
        "/task-1-hostel-concierge/api/resume",
        json={
            "thread_id": thread_id,
            "guest_id": "G105",
            "room": "305",
            "decisions": [
                {
                    "interrupt_id": pending["interrupt_id"],
                    "action_index": pending["action_index"],
                    "decision": "approve",
                }
            ],
            "demo_clock": "20:00",
        },
    )
    assert resumed.status_code == 200
    assert "ORD-" in resumed.json()["answer"]
