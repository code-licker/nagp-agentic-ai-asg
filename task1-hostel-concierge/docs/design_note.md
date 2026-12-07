# Design Note - Sunrise Hostel Concierge

1. Why an orchestrator with two specialists instead of one agent?
I split it into one main agent and two helpers (booking and kitchen) so each one stays focused on a single job instead of mixing up room rules and food rules. In `orchestrator_agent.py`, the main agent only talks to the two helpers and has no direct access to any tools, while it combines both replies if a guest asks about checkout and breakfast together. For a small app with 4 tools one agent could work, but splitting them made it much easier to keep prompts short and control who does what.

2. How approval and tool access are enforced in code, and why the prompt is not enough?
You cannot trust only the prompt because the AI can forget instructions or get tricked by user messages, so the rules are locked in Python code. `booking_agent.py` and `kitchen_agent.py` strictly block any tool outside their own list, and `config.py` pauses check-in, checkout, and food orders until the user clicks Approve or Reject. On top of that, loop limits stop infinite retries, and `mcp_client.py` plus `repository.py` lock the guest's room number from the login session so no one can look up another room.

3. How each hard case was tested?
All edge cases are tested automatically in `tests/` by running the real server locally with a fake test model so tests stay fast and repeatable. `test_allowlists.py` checks that booking and kitchen agents reject each other's tools, and `test_context_security.py` checks wrong rooms, invalid checkouts, closed kitchen times, and 0-stock food items. `test_hitl_and_limits.py` checks that stock does not change before approval, combined questions call both helpers, unclear prompts ask back, and stuck loops stop safely.
