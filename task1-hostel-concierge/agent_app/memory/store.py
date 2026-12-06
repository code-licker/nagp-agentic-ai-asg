"""SQLite store for UI conversation history and per-turn agent/MCP trace logs."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading
import uuid


class ConversationStore:
    def __init__(self, database_path: Path | str) -> None:
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    thread_id TEXT PRIMARY KEY,
                    guest_id TEXT NOT NULL,
                    room TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    thread_id TEXT NOT NULL,
                    guest_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    tool_names_json TEXT NOT NULL DEFAULT '[]',
                    trace_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                )
                """
            )

    def create_conversation(self, guest_id: str, room: str) -> str:
        thread_id = f"thread-{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO conversations (thread_id, guest_id, room, created_at) VALUES (?, ?, ?, ?)",
                (thread_id, guest_id.upper(), room, now),
            )
        return thread_id

    def get_conversation(self, thread_id: str, guest_id: str) -> dict[str, object]:
        with self._lock:
            row = self._conn.execute(
                "SELECT thread_id, guest_id, room, created_at FROM conversations WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
        if row is None or row["guest_id"] != guest_id.upper():
            raise ValueError(f"Conversation '{thread_id}' not found for guest '{guest_id}'.")
        return dict(row)

    def add_message(
        self,
        thread_id: str,
        guest_id: str,
        role: str,
        content: str,
        *,
        tool_names: list[str] | None = None,
        traces: list[dict[str, object]] | None = None,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO messages (thread_id, guest_id, role, content, tool_names_json, trace_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    thread_id,
                    guest_id.upper(),
                    role,
                    content,
                    json.dumps(tool_names or []),
                    json.dumps(traces or []),
                    now,
                ),
            )
            return int(cur.lastrowid)

    def list_messages(self, thread_id: str, guest_id: str) -> list[dict[str, object]]:
        self.get_conversation(thread_id, guest_id)
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, role, content, tool_names_json, trace_json, created_at
                FROM messages
                WHERE thread_id = ?
                ORDER BY id ASC
                """,
                (thread_id,),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "role": row["role"],
                "content": row["content"],
                "tool_names": json.loads(row["tool_names_json"]),
                "traces": json.loads(row["trace_json"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]
