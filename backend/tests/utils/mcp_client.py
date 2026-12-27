"""An MCP client session over streamable HTTP against the app in process.

The in-process transport runs no ASGI lifespan, so the helper starts the
server's session manager itself. A session manager runs once: build a
fresh app for each session.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import cast

import httpx
from fastapi import FastAPI
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult

from src.api.notice import notice

_BASE = "http://testserver"


@asynccontextmanager
async def mcp_session(app: FastAPI) -> AsyncGenerator[ClientSession]:
    server = cast(FastMCP, app.state.mcp_server)
    async with (
        server.session_manager.run(),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=_BASE
        ) as http,
        streamable_http_client(f"{_BASE}/mcp", http_client=http) as (
            read,
            write,
            _,
        ),
        ClientSession(read, write) as session,
    ):
        _ = await session.initialize()
        yield session


def answer_of(result: CallToolResult) -> dict[str, object]:
    """The answer without its notice, which every answer must carry."""
    content = dict(result.structuredContent or {})
    assert content.pop("notice", None) == notice()
    return content
