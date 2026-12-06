"""Entry point to run the Sunrise Hostel FastMCP server."""

from __future__ import annotations

import uvicorn

from .config import get_mcp_settings
from .server import create_app


def main() -> None:
    settings = get_mcp_settings()
    app = create_app(settings)
    uvicorn.run(app, host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
