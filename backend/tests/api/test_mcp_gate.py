import asyncio
from collections.abc import AsyncGenerator, Generator
from contextlib import contextmanager
from typing import cast

import httpx
import pytest
from fastapi import FastAPI
from mcp.server.fastmcp import FastMCP
from starlette.types import Message, Receive, Scope, Send

from src.api.mcp.gate import MAX_BODY_BYTES, McpGate
from src.application.answer_cache import AnswerCache
from src.domain.retrieval.layered_answer import ItemLookup
from src.main import create_app
from tests.utils.mcp_client import mcp_session


class _NeverAsked:
    def execute(
        self, item: str, location: str, provider: str | None = None
    ) -> ItemLookup:
        raise AssertionError((item, location, provider))


def _app(client_ip_header: str = "") -> FastAPI:
    @contextmanager
    def provide(_cache: AnswerCache) -> Generator[_NeverAsked]:
        yield _NeverAsked()

    return create_app(
        admin_enabled=False,
        look_up=provide,
        client_ip_header=client_ip_header,
    )


def _http(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        headers={"Accept": "application/json, text/event-stream"},
    )


_LIST = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


# The router serves "/mcp%0a", a trailing newline, as "/mcp".
_PATHS = ["/mcp", "/mcp/", "/mcp%0a", "/mcp%0a/"]


@pytest.mark.parametrize("path", _PATHS)
@pytest.mark.parametrize("method", ["GET", "DELETE", "PUT"])
async def test_only_post_is_served(method: str, path: str) -> None:
    async with _http(_app()) as http:
        response = await http.request(method, path)

    assert response.status_code == 405
    assert response.headers["allow"] == "POST"


@pytest.mark.parametrize("path", _PATHS)
async def test_a_body_past_the_cap_is_refused(path: str) -> None:
    async def chunks() -> AsyncGenerator[bytes]:
        for _ in range(3):
            yield b" " * (MAX_BODY_BYTES // 2)

    async with _http(_app()) as http:
        declared = await http.post(path, content=b" " * (MAX_BODY_BYTES + 1))
        undeclared = await http.post(path, content=chunks())

    assert declared.status_code == 413
    assert undeclared.status_code == 413


async def _never_reached(_s: Scope, _r: Receive, _d: Send) -> None:
    raise AssertionError("the request was passed on")


async def _status_of(
    receive: Receive, headers: list[tuple[bytes, bytes]]
) -> int:
    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    gate = McpGate(
        _never_reached, path="/mcp", client_ip_header="", body_seconds=0.01
    )
    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/mcp",
        "headers": headers,
        "client": ("10.1.2.3", 1),
    }
    await asyncio.wait_for(gate(scope, receive, send), 1)
    return cast(int, sent[0]["status"])


async def test_an_unfinished_body_is_given_up_on() -> None:
    async def stalled() -> Message:
        _ = await asyncio.Event().wait()
        raise AssertionError

    assert await _status_of(stalled, []) == 408


async def test_a_body_declared_too_large_is_never_read() -> None:
    async def unread() -> Message:
        raise AssertionError("the body was read")

    size = str(MAX_BODY_BYTES + 1).encode()

    assert await _status_of(unread, [(b"content-length", size)]) == 413


async def test_requests_that_call_no_tool_count_per_edge_address() -> None:
    app = _app(client_ip_header="X-Real-IP")
    server = cast(FastMCP, app.state.mcp_server)

    async def listed(http: httpx.AsyncClient, address: str) -> int:
        reply = await http.post(
            "/mcp", json=_LIST, headers={"X-Real-IP": address}
        )
        return reply.status_code

    async with server.session_manager.run(), _http(app) as http:
        statuses = [await listed(http, "203.0.113.7") for _ in range(121)]
        other = await listed(http, "203.0.113.8")
        elsewhere = await http.get("/health")

    assert statuses == [200] * 120 + [429]
    assert other == 200
    assert elsewhere.status_code == 200


async def test_a_trailing_slash_is_served_in_place() -> None:
    app = _app()
    async with mcp_session(app), _http(app) as http:
        response = await http.post("/mcp/", json=_LIST)

    assert response.status_code == 200
    assert "check_item" in response.text


@pytest.mark.parametrize(
    "message",
    [
        {
            "method": "tools/call",
            "params": {"arguments": {"item": "SECRET couch"}},
        },
        {
            "method": "tools/call",
            "params": {"name": "check_item", "arguments": "SECRET couch"},
        },
        {"method": "tools/call", "params": {"name": "SECRET couch"}},
        {"method": "SECRET/couch", "params": {"item": "SECRET couch"}},
    ],
)
async def test_a_malformed_call_logs_nothing_the_caller_typed(
    message: dict[str, object], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    app = _app()
    async with mcp_session(app), _http(app) as http:
        for body in (message | {"id": 1}, message):
            _ = await http.post("/mcp", json={"jsonrpc": "2.0"} | body)

    assert "SECRET" not in caplog.text
