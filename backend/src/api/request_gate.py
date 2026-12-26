"""Bounds requests before a route or the MCP SDK reads them (D105, D110).

The SDK reads up to 4 MiB per request and holds a stream open for each
GET, and the tool's own rate limit counts only well-formed calls. A form or
JSON route reads its whole body before any limit of its own runs.
"""

import asyncio
import re
from typing import Final, cast

from starlette.datastructures import Headers
from starlette.requests import ClientDisconnect, Request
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

# A real call is under 1 KB, and a sign-in form a few.
MAX_BODY_BYTES: Final = 16 * 1024
# Approving a batch lists the names it marks, hundreds of them in a large one.
_LOCAL_BODY_BYTES: Final = 1024 * 1024
_BODY_SECONDS: Final = 10.0
# A client sends about three messages before its first tool call.
REQUESTS_PER_CALL: Final = 4


class RequestGate:
    """Caps the size and time of every body, whatever the method: the SDK
    also reads one sent with a GET or OPTIONS. Limits callers, except for a
    GET, a HEAD or a browser's preflight. /mcp takes POST alone. Routes
    under `unlimited` or `local` have no caller limit; `local` ones, which
    only this machine reaches, also take larger bodies."""

    _app: ASGIApp
    _path: str
    _served: re.Pattern[str]
    _client_ip_header: str
    _body_seconds: float
    _rate_limit: RateLimit
    _other_rate_limit: RateLimit
    _unlimited: tuple[str, ...]
    _local: tuple[str, ...]

    def __init__(
        self,
        app: ASGIApp,
        *,
        path: str,
        client_ip_header: str,
        unlimited: tuple[str, ...] = (),
        local: tuple[str, ...] = (),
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
        self._other_rate_limit = RateLimit()
        self._unlimited = (*unlimited, *local)
        self._local = local

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        path = cast(str, scope["path"])
        is_mcp = self._served.match(path.rstrip("/")) is not None
        most = MAX_BODY_BYTES
        if not is_mcp and path.startswith(self._local):
            most = _LOCAL_BODY_BYTES
        refusal = self._refusal(scope, most, is_mcp=is_mcp)
        if refusal is None:
            try:
                async with asyncio.timeout(self._body_seconds):
                    body = await _read(receive, most)
            except ClientDisconnect:
                return
            except TimeoutError:
                refusal = _error(408, "body_too_slow")
            else:
                if body is None:
                    refusal = _error(413, "body_too_large")
                else:
                    # A redirect from /mcp/ would lose the https scheme.
                    inner = {**scope, "path": self._path} if is_mcp else scope
                    await self._app(inner, _replay(body, receive), send)
                    return
        await refusal(scope, receive, send)

    def _refusal(
        self, scope: Scope, most: int, *, is_mcp: bool
    ) -> Response | None:
        if is_mcp and scope["method"] != "POST":
            return _error(405, "method_not_allowed", {"Allow": "POST"})
        limit = self._rate_limit if is_mcp else self._other_rate_limit
        headers = Headers(scope=scope)
        exempt = not is_mcp and (
            scope["method"] in ("GET", "HEAD")
            or _is_preflight(scope, headers)
            or cast(str, scope["path"]).startswith(self._unlimited)
        )
        if not exempt and not limit.allow(
            client_key(Request(scope), self._client_ip_header)
        ):
            return _error(
                429, "rate_limited", {"Retry-After": str(RATE_WINDOW_SECONDS)}
            )
        declared = headers.get("content-length", "")
        if declared.isdecimal() and int(declared) > most:
            return _error(413, "body_too_large")
        return None


def _is_preflight(scope: Scope, headers: Headers) -> bool:
    """By the CORS middleware's own test: any other OPTIONS runs the route."""
    return (
        scope["method"] == "OPTIONS"
        and "origin" in headers
        and "access-control-request-method" in headers
    )


def _error(
    status: int, code: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    # Closed, so an unread body is not kept waiting on the connection.
    return JSONResponse(
        {"error": code},
        status_code=status,
        headers={"Connection": "close", **(headers or {})},
    )


async def _read(receive: Receive, most: int) -> bytes | None:
    body = b""
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            # Half a body must not pass for a whole one.
            raise ClientDisconnect
        body += cast(bytes, message.get("body", b""))
        if len(body) > most:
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
