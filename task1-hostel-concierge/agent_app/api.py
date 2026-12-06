"""FastAPI server hosting the Portal (/), Hostel Concierge UI (/task-1-hostel-concierge/), and REST API."""

from __future__ import annotations

from pathlib import Path
import sys
import threading
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from agents.builder import build_hostel_system
from config import AppSettings, get_app_settings
from memory.checkpointer import create_checkpointer
from memory.store import ConversationStore
from service import ConciergeService
from tools.mcp_client import fetch_admin_state, reset_admin_state

STATIC_DIR = APP_DIR / "static"


class CreateSessionRequest(BaseModel):
    guest_id: str | None = None
    room: str | None = None


class ChatRequest(BaseModel):
    thread_id: str
    guest_id: str
    room: str
    message: str = Field(..., min_length=1, max_length=2000)
    demo_clock: str | None = None


class ResumeDecisionItem(BaseModel):
    interrupt_id: str
    action_index: int = 0
    decision: Literal["approve", "edit", "reject"]
    edited_args: dict[str, Any] | None = None
    reason: str = ""


class ResumeRequest(BaseModel):
    thread_id: str
    guest_id: str
    room: str
    decisions: list[ResumeDecisionItem] = Field(..., min_length=1)
    demo_clock: str | None = None


def create_web_app(
    settings: AppSettings | None = None,
    *,
    service: ConciergeService | None = None,
) -> FastAPI:
    cfg = settings or get_app_settings()
    app = FastAPI(title="Sunrise Hostel Concierge")

    state: dict[str, Any] = {"service": service, "lock": threading.Lock()}

    def _get_service() -> ConciergeService:
        with state["lock"]:
            if state["service"] is not None:
                return state["service"]
            if not cfg.gemini_api_key:
                raise HTTPException(
                    status_code=503,
                    detail="GEMINI_API_KEY is not configured yet in the environment/secret.",
                )
            checkpointer = create_checkpointer(cfg.memory_db_path)
            store = ConversationStore(cfg.memory_db_path)
            agent = build_hostel_system(cfg, checkpointer=checkpointer)
            state["service"] = ConciergeService(agent, store)
            return state["service"]

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/")
    def portal_page():
        return FileResponse(STATIC_DIR / "portal.html")

    @app.get("/task-1-hostel-concierge")
    def task1_redirect():
        return RedirectResponse(url="/task-1-hostel-concierge/", status_code=307)

    @app.get("/task-1-hostel-concierge/")
    def task1_page():
        return FileResponse(STATIC_DIR / "task1.html")

    @app.get("/task-1-hostel-concierge/api/config")
    def task1_config():
        return {
            "default_guest_id": cfg.demo_guest_id,
            "default_room": cfg.demo_room,
            "orchestrator_model": cfg.orchestrator_model,
            "specialist_model": cfg.specialist_model,
            "max_model_steps": cfg.max_model_steps,
            "max_specialist_calls": cfg.max_specialist_calls,
            "max_tool_calls": cfg.max_tool_calls,
            "approval_tools": sorted(cfg.approval_policy.keys()),
            "has_gemini_key": bool(cfg.gemini_api_key) or (state["service"] is not None),
        }

    @app.get("/task-1-hostel-concierge/api/state")
    def task1_mcp_state(demo_clock: str | None = None):
        try:
            return fetch_admin_state(cfg.mcp_url, cfg.mcp_secret, demo_clock=demo_clock or cfg.demo_clock_time)
        except Exception as exc:
            return JSONResponse({"error": str(exc), "guests": [], "kitchen": {}}, status_code=502)

    @app.post("/task-1-hostel-concierge/api/reset")
    def task1_mcp_reset():
        try:
            return reset_admin_state(cfg.mcp_url, cfg.mcp_secret)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Failed to reset MCP state: {exc}") from exc

    @app.post("/task-1-hostel-concierge/api/session")
    def start_session(body: CreateSessionRequest):
        svc = _get_service()
        guest_id = (body.guest_id or cfg.demo_guest_id).strip().upper()
        room = (body.room or cfg.demo_room).strip()
        thread_id = svc.start_conversation(guest_id, room)
        return {"thread_id": thread_id, "guest_id": guest_id, "room": room}

    @app.get("/task-1-hostel-concierge/api/session/{thread_id}")
    def get_session(thread_id: str, guest_id: str):
        svc = _get_service()
        try:
            messages = svc.store.list_messages(thread_id, guest_id)
            pending = svc.pending_approvals(thread_id, guest_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"thread_id": thread_id, "messages": messages, "pending_actions": pending}

    @app.post("/task-1-hostel-concierge/api/chat")
    def chat_turn(body: ChatRequest):
        svc = _get_service()
        try:
            return svc.send(
                body.thread_id,
                body.guest_id.strip().upper(),
                body.room.strip(),
                body.message,
                demo_clock=body.demo_clock or cfg.demo_clock_time,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Agent execution failed: {exc}") from exc

    @app.post("/task-1-hostel-concierge/api/resume")
    def resume_turn(body: ResumeRequest):
        svc = _get_service()
        try:
            decisions = [item.model_dump(exclude_none=True) for item in body.decisions]
            return svc.resume_approvals(
                body.thread_id,
                body.guest_id.strip().upper(),
                body.room.strip(),
                decisions,  # type: ignore[arg-type]
                demo_clock=body.demo_clock or cfg.demo_clock_time,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Resume failed: {exc}") from exc

    return app


app = create_web_app()
