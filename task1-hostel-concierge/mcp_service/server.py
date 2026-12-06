"""FastMCP server exposing Sunrise Hostel Booking and Kitchen tools over Streamable HTTP."""

from __future__ import annotations

from typing import Annotated

from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .auth import (
    AuthError,
    AuthenticatedCaller,
    caller_from_headers,
    demo_clock_from_headers,
    idempotency_key_from_headers,
)
from .config import McpSettings
from .domain import CheckAction, OrderLineInput
from .repository import HostelRepository

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
WRITE = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
)


def create_server(settings: McpSettings, repository: HostelRepository | None = None) -> FastMCP:
    repository = repository or HostelRepository(settings.data_dir, default_clock=settings.demo_clock_time)
    mcp = FastMCP(
        "sunrise-hostel-mcp",
        host=settings.host,
        port=settings.port,
        stateless_http=True,
        json_response=True,
    )

    def headers(ctx: Context) -> dict[str, str]:
        request = ctx.request_context.request
        if request is None:
            raise ValueError("This server only accepts HTTP requests.")
        return {k.lower(): v for k, v in request.headers.items()}

    def caller(ctx: Context) -> AuthenticatedCaller:
        return caller_from_headers(headers(ctx), settings.jwt_secret)

    @mcp.tool(annotations=READ_ONLY)
    def get_my_booking(
        ctx: Context,
        requested_room: Annotated[
            str | None,
            Field(description="Optional room number if the guest explicitly asked about a specific room; leave omitted for the signed-in guest's own booking."),
        ] = None,
    ) -> dict[str, object]:
        """Get the signed-in guest's room number, check-in/checkout dates, and booking status. Scoped in code to the authenticated guest's room; requests for another room are refused."""
        return repository.get_my_booking(caller(ctx), requested_room=requested_room).model_dump()

    @mcp.tool(annotations=WRITE)
    def request_check_in_out(
        action: Annotated[CheckAction, Field(description="Whether to 'check_in' or 'check_out'.")],
        ctx: Context,
        scheduled_time: Annotated[
            str,
            Field(description="Requested time (e.g. 'tomorrow at 7 am', 'now'). Leave empty for immediate.", max_length=100),
        ] = "",
        requested_room: Annotated[
            str | None,
            Field(description="Optional room number if explicitly mentioned; access to another guest's room is refused."),
        ] = None,
    ) -> dict[str, object]:
        """Request check-in or checkout for the signed-in guest's booking. Write action: pauses for human approval before running and enforces valid booking state transitions."""
        req_headers = headers(ctx)
        return repository.request_check_in_out(
            caller_from_headers(req_headers, settings.jwt_secret),
            action,
            scheduled_time=scheduled_time,
            requested_room=requested_room,
            idempotency_key=idempotency_key_from_headers(req_headers),
        ).model_dump()

    @mcp.tool(annotations=READ_ONLY)
    def get_menu_and_hours(ctx: Context) -> dict[str, object]:
        """Check whether Sunrise Hostel's kitchen is open right now, view meal opening/closing hours, and list all menu items with prices, allergens, and live stock."""
        clock = demo_clock_from_headers(headers(ctx), settings.demo_clock_time)
        return repository.get_menu_and_hours(clock_override=clock).model_dump()

    @mcp.tool(annotations=WRITE)
    def place_kitchen_order(
        items: Annotated[list[OrderLineInput], Field(min_length=1, description="Items and quantities to order from the menu.")],
        ctx: Context,
        delivery_note: Annotated[str, Field(description="Optional delivery note or allergy instruction.", max_length=300)] = "",
        requested_room: Annotated[
            str | None,
            Field(description="Optional room number if explicitly specified; ordering to another guest's room is refused."),
        ] = None,
    ) -> dict[str, object]:
        """Place a kitchen order for the signed-in guest's room. Write action: pauses for human approval before running, and refuses if the kitchen is closed or an item is out of stock."""
        req_headers = headers(ctx)
        clock = demo_clock_from_headers(req_headers, settings.demo_clock_time)
        return repository.place_kitchen_order(
            caller_from_headers(req_headers, settings.jwt_secret),
            items,
            delivery_note=delivery_note,
            requested_room=requested_room,
            clock_override=clock,
            idempotency_key=idempotency_key_from_headers(req_headers),
        ).model_dump()

    return mcp


class JwtAndHealthMiddleware:
    """Exposes unauthenticated /healthz for k8s probes, service-only /admin/*, and Bearer JWT on /mcp."""

    def __init__(self, app: ASGIApp, secret: str, repository: HostelRepository) -> None:
        self.app = app
        self.secret = secret
        self.repository = repository

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path = scope.get("path", "")
            method = scope.get("method", "GET").upper()
            if path == "/healthz":
                response = JSONResponse({"status": "ok"})
                await response(scope, receive, send)
                return
            request_headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
            try:
                caller = caller_from_headers(request_headers, self.secret)
            except AuthError as exc:
                response = JSONResponse(
                    {"error": str(exc)}, status_code=401, headers={"WWW-Authenticate": "Bearer"}
                )
                await response(scope, receive, send)
                return
            if path == "/admin/state" and method == "GET":
                if caller.role != "concierge-service":
                    await JSONResponse({"error": "Forbidden"}, status_code=403)(scope, receive, send)
                    return
                clock = demo_clock_from_headers(request_headers, self.repository.default_clock)
                await JSONResponse(
                    {
                        "guests": self.repository.list_all_guests_public(),
                        "kitchen": self.repository.get_menu_and_hours(clock_override=clock).data,
                    }
                )(scope, receive, send)
                return
            if path == "/admin/reset" and method == "POST":
                if caller.role != "concierge-service":
                    await JSONResponse({"error": "Forbidden"}, status_code=403)(scope, receive, send)
                    return
                self.repository.reload()
                await JSONResponse({"status": "reset"})(scope, receive, send)
                return
        await self.app(scope, receive, send)


def create_app(settings: McpSettings, repository: HostelRepository | None = None) -> ASGIApp:
    """ASGI app serving MCP at /mcp with JWT auth and /healthz."""
    repo = repository or HostelRepository(settings.data_dir, default_clock=settings.demo_clock_time)
    app = create_server(settings, repo).streamable_http_app()
    return JwtAndHealthMiddleware(app, settings.jwt_secret, repo)
