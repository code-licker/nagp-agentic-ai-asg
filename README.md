# Sunrise Hostel Concierge & Incident Response Agent

Multi-agent hospitality concierge (LangGraph + FastMCP + Gemini) and smart incident triage workflow (n8n + Google Sheets + Gemini), containerized and deployable on k3s.

## Project Structure

- `task1-hostel-concierge/` - Multi-agent concierge service for Sunrise Hostel
  - `mock-data/` - JSON datasets (`guests.json`, `menu.json`, `kitchen_hours.json`)
  - `mcp_service/` - Streamable HTTP FastMCP server (`get_my_booking`, `request_check_in_out`, `get_menu_and_hours`, `place_kitchen_order`) with signed JWT room scoping and idempotency keys
  - `agent_app/` - Orchestrator + Booking and Kitchen specialists (`gemini-3.5-flash-lite`), tool allow-lists, call limits, HITL middleware, SQLite checkpointer, FastAPI Web UI (`/`, `/task-1-hostel-concierge/`), and CLI
  - `scripts/run_reference_traces.py` - Executes sample conversations and saves JSON/Markdown traces under `docs/traces/`
  - `tests/` - Integration tests against the FastMCP server
  - `docs/` - Architecture [design_note.md](task1-hostel-concierge/docs/design_note.md) and saved `traces/`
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
