"""Bounds every request to /mcp before the MCP SDK reads it (D105).

The SDK reads up to 4 MiB per request and holds a stream open for each
GET, and the tool's own rate limit counts only well-formed calls.
"""

import asyncio
import re
from typing import Final, cast

from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import compile_path
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.api.rate_limit import (
    GLOBAL_RATE_LIMIT,
    RATE_LIMIT,
    RATE_WINDOW_SECONDS,
    RateLimit,
    client_key,
)

# A real call is under 1 KB.
MAX_BODY_BYTES: Final = 16 * 1024
_BODY_SECONDS: Final = 10.0
# A client sends about three messages before its first tool call.
REQUESTS_PER_CALL: Final = 4


class McpGate:
    _app: ASGIApp
    _path: str
    _served: re.Pattern[str]
    _client_ip_header: str
    _body_seconds: float
    _rate_limit: RateLimit

    def __init__(
        self,
        app: ASGIApp,
        *,
        path: str,
        client_ip_header: str,
        body_seconds: float = _BODY_SECONDS,
    ) -> None:
        self._app = app
        self._path = path
        # The router's own pattern: it also matches "/mcp\n", which comparing
        # paths would let through.
        self._served = compile_path(path)[0]
        self._client_ip_header = client_ip_header
        self._body_seconds = body_seconds
        self._rate_limit = RateLimit(
            limit=RATE_LIMIT * REQUESTS_PER_CALL,
            global_limit=GLOBAL_RATE_LIMIT * REQUESTS_PER_CALL,
        )

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if (
            scope["type"] != "http"
            or self._served.match(cast(str, scope["path"]).rstrip("/")) is None
        ):
            await self._app(scope, receive, send)
            return
        refusal = self._refusal(scope)
        if refusal is None:
            try:
                async with asyncio.timeout(self._body_seconds):
                    body = await _read(receive)
            except TimeoutError:
                refusal = _error(408, "body_too_slow")
            else:
                if body is None:
                    refusal = _error(413, "body_too_large")
                else:
                    # A redirect from /mcp/ would lose the https scheme.
                    inner = {**scope, "path": self._path}
                    await self._app(inner, _replay(body, receive), send)
                    return
        await refusal(scope, receive, send)

    def _refusal(self, scope: Scope) -> Response | None:
        if scope["method"] != "POST":
            return _error(405, "method_not_allowed", {"Allow": "POST"})
        if not self._rate_limit.allow(
            client_key(Request(scope), self._client_ip_header)
        ):
            return _error(
                429, "rate_limited", {"Retry-After": str(RATE_WINDOW_SECONDS)}
            )
        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdecimal() and int(declared) > MAX_BODY_BYTES:
            return _error(413, "body_too_large")
        return None


def _error(
    status: int, code: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    # Closed, so an unread body is not kept waiting on the connection.
    return JSONResponse(
        {"error": code},
        status_code=status,
        headers={"Connection": "close", **(headers or {})},
    )


async def _read(receive: Receive) -> bytes | None:
    body = b""
    while True:
        message = await receive()
        body += cast(bytes, message.get("body", b""))
        if len(body) > MAX_BODY_BYTES:
            return None
        if not message.get("more_body", False):
            return body


def _replay(body: bytes, receive: Receive) -> Receive:
    sent = False

    async def replay() -> Message:
        nonlocal sent
        if sent:
            return await receive()
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return replay
