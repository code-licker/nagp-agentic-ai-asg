"""Rich interactive CLI for Sunrise Hostel Concierge."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from agents.builder import build_hostel_system
from config import get_app_settings
from memory.checkpointer import create_checkpointer
from memory.store import ConversationStore
from service import ConciergeService

console = Console()


def main() -> None:
    settings = get_app_settings()
    checkpointer = create_checkpointer(settings.memory_db_path)
    store = ConversationStore(settings.memory_db_path)
    agent = build_hostel_system(settings, checkpointer=checkpointer)
    service = ConciergeService(agent, store)

    guest_id = settings.demo_guest_id
    room = settings.demo_room
    thread_id = service.start_conversation(guest_id, room)

    console.print(
        Panel.fit(
            f"[bold cyan]Sunrise Hostel Concierge[/bold cyan]\n"
            f"Logged in as [bold]{guest_id}[/bold] (Room [bold]{room}[/bold]) · Model: [green]{settings.orchestrator_model}[/green]\n"
            f"Thread: {thread_id}\n"
            "Commands: /reset (new thread), /exit",
            border_style="cyan",
        )
    )

    while True:
        try:
            text = Prompt.ask("\n[bold yellow]Guest[/bold yellow]").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text == "/exit":
            break
        if text == "/reset":
            thread_id = service.start_conversation(guest_id, room)
            console.print(f"[dim]Started fresh thread: {thread_id}[/dim]")
            continue

        turn = service.send(thread_id, guest_id, room, text, demo_clock=settings.demo_clock_time)
        for ev in turn["traces"]:
            console.print(
                f"[dim]  [{ev['agent']}] {ev['kind']}: {ev['name']} args={json.dumps(ev['args'])} -> {ev['output'][:160]}[/dim]"
            )

        while turn["pending_approval"]:
            for action in turn["pending_actions"]:
                console.print(
                    Panel(
                        f"Tool: [bold]{action['name']}[/bold]\nArgs: {json.dumps(action['args'], indent=2)}",
                        title="Approval Required",
                        border_style="magenta",
                    )
                )
            decision = Prompt.ask("Decision", choices=["approve", "reject"], default="approve")
            reason = ""
            if decision == "reject":
                reason = Prompt.ask("Rejection reason (optional)", default="Guest declined action")
            turn = service.resume(
                thread_id,
                guest_id,
                room,
                decision,
                reason=reason,
                demo_clock=settings.demo_clock_time,
            )
            for ev in turn["traces"]:
                console.print(
                    f"[dim]  [{ev['agent']}] {ev['kind']}: {ev['name']} -> {ev['output'][:160]}[/dim]"
                )

        console.print(Panel(turn["answer"], title="Concierge", border_style="green"))


if __name__ == "__main__":
    main()
