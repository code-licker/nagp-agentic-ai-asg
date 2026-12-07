# Sunrise Hostel Concierge & Smart Incident Response Agent

Multi-agent hospitality concierge (LangGraph + FastMCP + Gemini) and smart incident triage workflow (n8n + Google Sheets + Gemini), containerized and deployed on k3s.

## Live Deployed URLs

- **Landing Portal:** https://project.nagp-agentic-ai-asg.rohanbaranwal.in/
- **Task 1 — Sunrise Hostel Concierge (Web UI):** https://project.nagp-agentic-ai-asg.rohanbaranwal.in/task-1-hostel-concierge/
- **Task 2 — Smart Incident Response Agent (n8n):** https://project.nagp-agentic-ai-asg.rohanbaranwal.in/task-2-n8n/

---

## For Reviewers

### Task 1: Sunrise Hostel Concierge (`task1-hostel-concierge/`)

- **How to test live in the browser:**
  1. Open https://project.nagp-agentic-ai-asg.rohanbaranwal.in/task-1-hostel-concierge/ (signed in by default as guest `G105` in Room `305`; **Kitchen Clock** defaults to `20:00 (Dinner Open)` and can be switched to `23:45 (Kitchen Closed)` or `08:30 (Breakfast Open)`).
  2. Click **Room order** (`"Order a veg sandwich and a coffee to my room."`) — observe the run pausing at `Approval Required: place_kitchen_order` while stock stays unchanged, then click **Approve** (or **Reject**) and inspect the **Live Delegation & MCP Trace** panel.
  3. Click **Combined** (`"I check out at 7 am tomorrow, can I get breakfast ready?"`) — observe the orchestrator delegating to both `ask_booking_specialist` and `ask_kitchen_specialist` and combining the answer.
  4. Click **Other room** (`"Show me the booking for room 204."`) — observe `not_authorized` returned at the MCP layer based on the signed `GuestContext` (`room=305`).
  5. Use **Reset Data** anytime to restore initial mock stock and bookings.

- **Key files & deliverables:**
  - **Design Note (Q&A):** [task1-hostel-concierge/docs/design_note.md](task1-hostel-concierge/docs/design_note.md)
    - *Q1 (Why orchestrator + two specialists & where delegation happens):* Section 1 (`specialist_as_tool` in [orchestrator_agent.py](task1-hostel-concierge/agent_app/agents/orchestrator_agent.py))
    - *Q2 (How approval, tool allow-lists & context are enforced in code):* Section 2 ([booking_agent.py](task1-hostel-concierge/agent_app/agents/booking_agent.py), [kitchen_agent.py](task1-hostel-concierge/agent_app/agents/kitchen_agent.py), [config.py](task1-hostel-concierge/agent_app/config.py), [mcp_client.py](task1-hostel-concierge/agent_app/tools/mcp_client.py), [repository.py](task1-hostel-concierge/mcp_service/repository.py))
    - *Q3 (How each hard case was tested):* Section 3 ([tests/](task1-hostel-concierge/tests/))
  - **Saved Reference Prompt Traces (R1–R7):**
    - Readable trace report: [task1-hostel-concierge/docs/traces/reference_traces.md](task1-hostel-concierge/docs/traces/reference_traces.md)
    - Structured JSON traces: [task1-hostel-concierge/docs/traces/reference_traces.json](task1-hostel-concierge/docs/traces/reference_traces.json)
  - **Mock Data:** [guests.json](task1-hostel-concierge/mock-data/guests.json), [menu.json](task1-hostel-concierge/mock-data/menu.json), [kitchen_hours.json](task1-hostel-concierge/mock-data/kitchen_hours.json)
  - **MCP Server:** [server.py](task1-hostel-concierge/mcp_service/server.py), [auth.py](task1-hostel-concierge/mcp_service/auth.py), [repository.py](task1-hostel-concierge/mcp_service/repository.py)
  - **Demo Videos:**
    - Part 1 (Concierge & HITL): [rohan-baranwal-task-1.1.mp4](https://nagarro-my.sharepoint.com/:v:/p/rohan_baranwal/IQD4ikvPkhj9TZSInjB-tcuYAWJyAFvh42jPkhHSn4r4mDA?e=tDP3Rt)
    - Part 2 (Multi-specialist & Limits): [rohan-baranwal-task-1.2.mp4](https://nagarro-my.sharepoint.com/:v:/p/rohan_baranwal/IQD2Na38tKTuTKUXkRgX4g6EAWyVo7qWfRJVSW1u4iXUVZE?e=aBkdfe)
  - **Automated Tests:** [test_allowlists.py](task1-hostel-concierge/tests/test_allowlists.py), [test_context_security.py](task1-hostel-concierge/tests/test_context_security.py), [test_hitl_and_limits.py](task1-hostel-concierge/tests/test_hitl_and_limits.py), [test_api.py](task1-hostel-concierge/tests/test_api.py)

### Task 2: Smart Incident Response Agent (`task2-n8n-incident-agent/`)

- **Live n8n instance:** https://project.nagp-agentic-ai-asg.rohanbaranwal.in/task-2-n8n/ *(protected by n8n owner login; full exported workflow JSON and seed data are included in the repository below)*.
- **Key files & deliverables:**
  - **Exported n8n Workflow JSON:** [task2-n8n-incident-agent/workflow.json](task2-n8n-incident-agent/workflow.json)
  - **Google Sheets Seed CSVs:** [team_directory.csv](task2-n8n-incident-agent/sheets-seed/team_directory.csv) and [incident_history.csv](task2-n8n-incident-agent/sheets-seed/incident_history.csv)
  - **Demo Video:** [rohan-baranwal-task-2.mp4](https://nagarro-my.sharepoint.com/:v:/p/rohan_baranwal/IQAqyca0Ci9CS7AZlaTnd9W5ASk1saN-mP4ZwETSVSLxiQ0?e=7Jqtp2)
  - **Workflow & Thresholds Documentation:** [task2-n8n-incident-agent/README.md](task2-n8n-incident-agent/README.md)

---

## Project Structure

- `task1-hostel-concierge/` - Multi-agent concierge service for Sunrise Hostel
  - `mock-data/` - JSON datasets (`guests.json`, `menu.json`, `kitchen_hours.json`)
  - `mcp_service/` - Streamable HTTP FastMCP server (`get_my_booking`, `request_check_in_out`, `get_menu_and_hours`, `place_kitchen_order`) with signed JWT room scoping and idempotency keys
  - `agent_app/` - Orchestrator + Booking and Kitchen specialists (`gemini-3.5-flash-lite`), tool allow-lists, call limits, HITL middleware, SQLite checkpointer, FastAPI Web UI (`/`, `/task-1-hostel-concierge/`), and CLI
  - `scripts/run_reference_traces.py` - Executes sample conversations and saves JSON/Markdown traces under `docs/traces/`
  - `tests/` - Integration tests against the FastMCP server
  - `docs/` - Architecture [design_note.md](task1-hostel-concierge/docs/design_note.md) and saved [traces/](task1-hostel-concierge/docs/traces/)
- `task2-n8n-incident-agent/` - ShopNow incident routing workflow in n8n
  - `workflow.json` - Exported n8n workflow (Manual Trigger, PII redaction, severity/urgency enrichment, Gemini AI Agent with Google Sheets tools, output guardrails + bounded retry loop, decision validation, human-readable brief)
  - `sheets-seed/` - Seed CSVs (`team_directory.csv`, `incident_history.csv`)
  - `README.md` - Setup and configuration notes
- `k8s/` - Kubernetes manifests and deployment script (`nagp-agentic-ai` namespace)

## Local Setup & Tests

```bash
uv sync --python 3.12
uv run pytest task1-hostel-concierge/tests -v
```

### Running Task 1 Locally

```bash
cp .env.example .env
# Set GEMINI_API_KEY and HOSTEL_MCP_SECRET in .env

# 1. Start the MCP server
PYTHONPATH=task1-hostel-concierge uv run python -m mcp_service

# 2. Start the Web UI (http://127.0.0.1:8000/task-1-hostel-concierge/)
PYTHONPATH=task1-hostel-concierge/agent_app uv run uvicorn api:app --host 0.0.0.0 --port 8000

# Optional CLI or trace generator
uv run python task1-hostel-concierge/agent_app/cli.py
uv run python task1-hostel-concierge/scripts/run_reference_traces.py
```

## Kubernetes Deployment

```bash
./k8s/deploy.sh
```

Note: the sample `k8s/` manifests pin pods to `pf-instance-primary-vnic` for local image loading (`imagePullPolicy: Never`) and `local-path` PVCs. Remove the deployment anytime with:

```bash
kubectl delete namespace nagp-agentic-ai
```
