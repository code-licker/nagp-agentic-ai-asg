# ShopNow Smart Incident Response Agent (n8n)

An n8n workflow that triages incoming front-desk customer support incident reports, masks sensitive customer data, enriches severity and urgency context, looks up team ownership and past incidents in Google Sheets using Gemini (`gemini-3.5-flash-lite`), validates output constraints with a bounded retry loop, and formats a concise action brief.

## Google Sheets Setup (`ShopNow Support Data`)

1. Create a Google Sheet named `ShopNow Support Data` with two sheets/tabs:
   - `Team Directory` (seed data in `sheets-seed/team_directory.csv`)
   - `Incident History` (seed data in `sheets-seed/incident_history.csv`)
2. In Google Cloud Console, enable **Google Sheets API** (and **Google Drive API** if browsing sheets by name), create a Service Account with a JSON key, and share the spreadsheet (`Viewer` access) with the service account `client_email`.

## n8n Import & Credentials

1. Open n8n (`/task-2-n8n/`) and import `workflow.json`.
2. Configure credentials:
   - **Google Gemini(PaLM) Api** on `Google Gemini Chat Model` and `Google Gemini Validator Model` (model `gemini-3.5-flash-lite`).
   - **Google Service Account API** (`Service Account` auth) on `Team Directory Tool`, `Incident History Tool`, `Load Team Directory Reference`, and `Load Incident History Reference`, pointing each to your `ShopNow Support Data` spreadsheet ID and matching tab.

## Workflow Stages & Guardrails

1. **Input & PII Redaction (`Redact Sensitive Text (Guardrail)`):** Masks email addresses, JWTs/API keys, phone numbers, and long numeric strings (e.g. card numbers) before any LLM call.
2. **Context Enrichment (`Context Enrichment` & `Prepare Routing Context`):**
   - `severity_hint`: `high` (`users_affected >= 50` or critical payment/outage terms with `>= 10` users), `medium` (`users_affected >= 10` or critical terms), otherwise `low`.
   - `urgency`: `prolonged` (`minutes_since_start >= 60`), `ongoing` (`>= 15`), otherwise `new`.
   - Loads Team Directory and Incident History reference lists once before routing so retry loops never multiply sheet rows.
3. **Agent Routing (`Incident Routing Agent`):** Queries `Team Directory Tool` for ownership/contacts and `Incident History Tool` when symptoms may match past incidents.
4. **Output Guardrails & Bounded Retry:** Checks that `primary_team` is either `"Out of scope"` (for non-engineering/off-topic reports) or an exact match in `Team Directory`, `high` severity is not downplayed as passive monitoring, and `matched_incident_id` is `"None"` or a real ID from `Incident History`. Up to 2 retries pass failure reasons back to the agent before falling back to `Manual Routing Fallback`.
5. **Decision Validation & Summary:** Uses `Decision Validation` (Gemini LLM chain) to check action-to-severity fit and urgency-aligned tone, then formats a plain-text front-desk brief.
