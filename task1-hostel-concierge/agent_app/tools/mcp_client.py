"""MCP client loading Sunrise Hostel tools and injecting trusted GuestContext via signed JWT."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import time
from typing import Any, cast

import httpx
import jwt
from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, StructuredTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.interceptors import MCPToolCallRequest, ToolCallInterceptor
from mcp.types import CallToolResult, TextContent

from domain import GuestContext, TraceEvent
from tools.trace_collector import record_trace

SERVICE_SUBJECT = "concierge-service"
TOKEN_TTL_SECONDS = 60


class McpSetupError(RuntimeError):
    """Raised when the Sunrise Hostel MCP server is not configured or unreachable."""


def _mint_token(
    subject: str,
    secret: str,
    *,
    room: str | None = None,
    role: str = "guest",
) -> str:
    claims: dict[str, Any] = {
        "sub": subject,
        "role": role,
        "exp": int(time.time()) + TOKEN_TTL_SECONDS,
    }
    if room is not None:
        claims["room"] = room
    return jwt.encode(claims, secret, algorithm="HS256")


def _extract_result_text(result: Any) -> str:
    content = getattr(result, "content", None)
    if isinstance(content, list):
        parts = [getattr(item, "text", str(item)) for item in content]
        return "\n".join(parts)
    return str(result)


def _act_as_signed_in_guest(secret: str) -> ToolCallInterceptor:
    """Inject trusted GuestContext (guest_id, room) as a signed JWT; never trust model args."""

    async def interceptor(request: MCPToolCallRequest, handler):
        runtime = cast("ToolRuntime[GuestContext] | None", request.runtime)
        if runtime is None or runtime.context is None:
            raise RuntimeError("Hostel MCP tools can only run with a trusted GuestContext.")

        ctx = runtime.context
        headers: dict[str, str] = {
            "Authorization": f"Bearer {_mint_token(ctx.guest_id, secret, room=ctx.room, role='guest')}",
            "Idempotency-Key": f"{request.name}:{runtime.tool_call_id or 'call'}",
        }
        if ctx.demo_clock:
            headers["X-Demo-Clock"] = ctx.demo_clock

        started = time.monotonic()
        try:
            result = await handler(request.override(headers=headers))
            elapsed_ms = int((time.monotonic() - started) * 1000)
            record_trace(
                TraceEvent(
                    agent="mcp_server",
                    kind="mcp_tool",
                    name=request.name,
                    args=dict(request.args or {}),
                    output=_extract_result_text(result)[:600],
                    duration_ms=elapsed_ms,
                )
            )
            return result
        except Exception as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            message = f"Hostel MCP service unavailable: {type(exc).__name__}: {exc}"
            record_trace(
                TraceEvent(
                    agent="mcp_server",
                    kind="mcp_tool",
                    name=request.name,
                    args=dict(request.args or {}),
                    output=message,
                    duration_ms=elapsed_ms,
                )
            )
            return CallToolResult(isError=True, content=[TextContent(type="text", text=message)])

    return interceptor


def _allow_sync_calls(tool: BaseTool) -> BaseTool:
    if not isinstance(tool, StructuredTool) or tool.func or not tool.coroutine:
        return tool
    coro = tool.coroutine

    def run(runtime: ToolRuntime, **arguments: Any) -> Any:
        return asyncio.run(coro(runtime=runtime, **arguments))

    tool.func = run
    return tool


def load_hostel_tools(url: str, secret: str) -> list[BaseTool]:
    """Discover tools from the FastMCP server; schemas and descriptions come from the server."""
    if not secret:
        raise McpSetupError("HOSTEL_MCP_SECRET is not set.")
    client = MultiServerMCPClient(
        {
            "hostel": {
                "transport": "streamable_http",
                "url": url,
                "headers": {
                    "Authorization": f"Bearer {_mint_token(SERVICE_SUBJECT, secret, role='concierge-service')}"
                },
            }
        },
        tool_interceptors=[_act_as_signed_in_guest(secret)],
    )
    try:
        tools = asyncio.run(client.get_tools())
    except Exception as exc:
        raise McpSetupError(f"Cannot load tools from hostel MCP server at {url}: {exc}") from exc
    return [_allow_sync_calls(tool) for tool in tools]


def _admin_base_url(mcp_url: str) -> str:
    return mcp_url.rstrip("/").removesuffix("/mcp")


def fetch_admin_state(mcp_url: str, secret: str, demo_clock: str | None = None) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {_mint_token(SERVICE_SUBJECT, secret, role='concierge-service')}"
    }
    if demo_clock:
        headers["X-Demo-Clock"] = demo_clock
    resp = httpx.get(f"{_admin_base_url(mcp_url)}/admin/state", headers=headers, timeout=5.0)
    resp.raise_for_status()
    return cast(dict[str, Any], resp.json())


def reset_admin_state(mcp_url: str, secret: str) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {_mint_token(SERVICE_SUBJECT, secret, role='concierge-service')}"
    }
    resp = httpx.post(f"{_admin_base_url(mcp_url)}/admin/reset", headers=headers, timeout=5.0)
    resp.raise_for_status()
    return cast(dict[str, Any], resp.json())
