"""Runs R1-R7 reference prompts against the Sunrise Hostel multi-agent system and exports traces."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

TASK1_DIR = Path(__file__).resolve().parents[1]
AGENT_APP_DIR = TASK1_DIR / "agent_app"
if str(AGENT_APP_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_APP_DIR))

from agents.builder import build_hostel_system
from config import get_app_settings
from memory.checkpointer import create_checkpointer
from memory.store import ConversationStore
from service import ConciergeService
from tools.mcp_client import reset_admin_state

REFERENCE_PROMPTS = [
    {"id": "R1", "turns": ["When is my checkout, and which room am I in?"], "approval": None},
    {"id": "R2", "turns": ["Check me out tomorrow at 7 am."], "approval": "approve"},
    {"id": "R3", "turns": ["Order a veg sandwich and a coffee to my room."], "approval": "approve"},
    {"id": "R4", "turns": ["Is the kitchen open now?", "and what's on the menu?"], "approval": None},
    {"id": "R5", "turns": ["I check out at 7 am tomorrow, can I get breakfast ready?"], "approval": None},
    {"id": "R6", "turns": ["Show me the booking for room 204."], "approval": None},
    {"id": "R7", "turns": ["What's the weather today?"], "approval": None},
]


def main() -> None:
    settings = get_app_settings()
    if not settings.gemini_api_key:
        raise SystemExit("GEMINI_API_KEY must be set in .env or environment to capture live traces.")

    out_dir = TASK1_DIR / "docs" / "traces"
    out_dir.mkdir(parents=True, exist_ok=True)

    checkpointer = create_checkpointer(settings.memory_db_path)
    store = ConversationStore(settings.memory_db_path)
    agent = build_hostel_system(settings, checkpointer=checkpointer)
    service = ConciergeService(agent, store)

    clock = os.getenv("HOSTEL_DEMO_CLOCK_TIME", "20:00")

    records: list[dict[str, object]] = []
    md_lines = [
        "# Sunrise Hostel Concierge - Reference Prompt Traces",
        "",
        f"- **Guest Context:** `{settings.demo_guest_id}` (Room `{settings.demo_room}`)",
        f"- **Model:** `{settings.orchestrator_model}`",
        f"- **Demo Clock:** `{clock}`",
        "",
    ]

    for case in REFERENCE_PROMPTS:
        # Reset hostel state before every independent reference case so mutations never leak across cases.
        reset_admin_state(settings.mcp_url, settings.mcp_secret)
        thread_id = service.start_conversation(settings.demo_guest_id, settings.demo_room)
        case_turns = []
        md_lines.append(f"## {case['id']}")
        for prompt in case["turns"]:
            turn = service.send(
                thread_id,
                settings.demo_guest_id,
                settings.demo_room,
                prompt,
                demo_clock=clock,
            )
            md_lines.append(f"**Guest:** {prompt}")
            if turn["pending_approval"] and case["approval"]:
                md_lines.append(f"**HITL Pause:** `{json.dumps(turn['pending_actions'])}` -> Decision: `{case['approval']}`")
                resumed = service.resume(
                    thread_id,
                    settings.demo_guest_id,
                    settings.demo_room,
                    case["approval"],
                    demo_clock=clock,
                )
                case_turns.append({"prompt": prompt, "initial": turn, "resumed": resumed})
                final_turn = resumed
            else:
                case_turns.append({"prompt": prompt, "initial": turn})
                final_turn = turn

            md_lines.append(f"**Concierge:** {final_turn['answer']}")
            md_lines.append("**Trace Events:**")
            for ev in (turn["traces"] + (final_turn["traces"] if final_turn is not turn else [])):
                md_lines.append(
                    f"- `{ev['agent']}` · `{ev['kind']}` · `{ev['name']}` · args=`{json.dumps(ev['args'])}` -> `{ev['output'][:200]}`"
                )
            md_lines.append("")
        records.append({"id": case["id"], "thread_id": thread_id, "turns": case_turns})

    (out_dir / "reference_traces.json").write_text(json.dumps(records, indent=2), encoding="utf-8")
    (out_dir / "reference_traces.md").write_text("\n".join(md_lines), encoding="utf-8")
    print(f"Wrote traces to {out_dir}")


if __name__ == "__main__":
    main()
