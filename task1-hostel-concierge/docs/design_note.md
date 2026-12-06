# Sunrise Hostel Concierge - Design Note

## 1. Why an orchestrator with two specialists instead of one agent?

I split the concierge into a central orchestrator (`hostel_orchestrator`) and two domain specialists (`booking_specialist` and `kitchen_specialist`) mainly to keep each agent's prompt, tools, and context small and focused.

Delegation happens in `task1-hostel-concierge/agent_app/agents/orchestrator_agent.py` inside `specialist_as_tool()`. That helper wraps each specialist's compiled LangGraph agent as a regular LangChain `@tool` (`ask_booking_specialist` and `ask_kitchen_specialist`). In `build_orchestrator_agent()`, the orchestrator only receives those two delegation tools and has no direct access to any MCP booking or kitchen tool. When a guest asks something that touches both domains (for example, checking out at 7 am and asking about breakfast), the orchestrator invokes both tools and merges the replies into a single response.

Honestly, for a small demo with only four tools, a single ReAct agent would probably have been enough to handle basic requests. Still, separating them paid off once approval flows, booking status rules, stock checks, and multi-turn memory came together. Keeping the orchestrator as the only agent with a `SqliteSaver` checkpointer means specialists get a clean, self-contained request without carrying unrelated chat history, and each specialist only sees two tools instead of four.

## 2. How I enforced approval and tool access in code (and why prompts are not enough)

System prompts are just instructions to an LLM. Even at temperature 0, a model can misinterpret an edge case, hallucinate a confirmation, or get steered by user input (such as asking for room 204 when logged into room 305). Because of that, every safety boundary is enforced in Python rather than relying on prompt wording:

- **Tool allow-lists:** `booking_agent.py` defines `BOOKING_TOOL_NAMES = ["get_my_booking", "request_check_in_out"]` and `kitchen_agent.py` defines `KITCHEN_TOOL_NAMES = ["get_menu_and_hours", "place_kitchen_order"]`. Both `select_allowed_tools()` in `builder.py` and the checks at the top of `build_booking_agent()` / `build_kitchen_agent()` reject any unexpected tool with a `ValueError`.
- **Human-in-the-loop approval:** `DEFAULT_APPROVAL_POLICY` in `config.py` configures LangChain's `HumanInTheLoopMiddleware` on `request_check_in_out` and `place_kitchen_order`. Because specialists are built with `checkpointer=None` while the orchestrator holds the SQLite checkpointer, an interrupt inside a specialist pauses the whole conversation graph before the MCP call runs. On resume (`Command(resume=...)`), the MCP client sends an `Idempotency-Key` tied to `tool_call_id` so an approved action cannot execute twice.
- **Limits and guest context:** Every agent uses `ModelCallLimitMiddleware` and `ToolCallLimitMiddleware` so a stuck model cannot loop indefinitely. For identity, the app passes `GuestContext(guest_id, room)` through LangGraph `ToolRuntime`. `_act_as_signed_in_guest()` in `mcp_client.py` signs those values into a short-lived HS256 JWT header, and `mcp_service/repository.py` rejects any `requested_room` that does not match the token's `room`. The model never supplies or overrides `guest_id` or `room`.

## 3. How each hard case was tested

The offline suite under `task1-hostel-concierge/tests/` spins up the real FastMCP Streamable HTTP server on a free local port and drives the full LangGraph multi-agent graph with deterministic fake models so edge cases are repeatable without depending on network or LLM variance:

- **Cross-specialist tool isolation (`test_allowlists.py`):** Verifies `build_kitchen_agent()` raises `ValueError` if given `get_my_booking` or `request_check_in_out`, `build_booking_agent()` raises `ValueError` if given kitchen tools, and the orchestrator only binds the two specialist tools.
- **Authorization and invalid domain states (`test_context_security.py`):** Verifies unauthenticated MCP calls return `401`, a room `305` guest asking about or ordering for room `204` returns `not_authorized`, invalid booking transitions (`booked -> check_out`, `checked-out -> check_in`) are rejected, closed-kitchen orders fail cleanly, and ordering an out-of-stock item (`Avocado Croissant`, stock `0`) is refused without changing stock.
- **HITL pause/resume, dual delegation, and loop limits (`test_hitl_and_limits.py`):** Verifies stock does not change while paused, approving decrements stock once, rejecting cancels without mutating booking or menu state, combined booking + kitchen queries invoke both specialists, and an endlessly looping fake model is stopped cleanly by `ModelCallLimitMiddleware` and `ToolCallLimitMiddleware`.
