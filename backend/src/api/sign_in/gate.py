"""Answers 401 to a call of the signed-in tool with no valid token (DO-2).

An MCP client starts its sign-in on an HTTP 401, which a tool's own answer
cannot send. Every other message passes, whatever its token, so
`check_item` stays anonymous (D18).
"""

from collections.abc import Callable
from typing import Final, Literal, cast

from pydantic import BaseModel, ValidationError
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Far above any real call; a longer body reaches the tool, which checks the
# token itself.
_MAX_READ: Final = 64 * 1024


class _Named(BaseModel):
    name: str


class _ToolCall(BaseModel):
    method: Literal["tools/call"]
    params: _Named


class SignInGate:
    _app: ASGIApp
    _path: str
    _tool: str
    _signed_in: Callable[[str | None], bool]
    _challenge: str

    def __init__(
        self,
        app: ASGIApp,
        *,
        path: str,
        tool: str,
        signed_in: Callable[[str | None], bool],
        metadata_url: str,
    ) -> None:
        self._app = app
        self._path = path
        self._tool = tool
        self._signed_in = signed_in
        self._challenge = (
            f'Bearer error="invalid_token", resource_metadata="{metadata_url}"'
        )

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"] != self._path
            or self._signed_in(Headers(scope=scope).get("authorization"))
        ):
            await self._app(scope, receive, send)
            return
        read: list[Message] = []
        body = b""
        while len(body) <= _MAX_READ:
            message = await receive()
            read.append(message)
            body += cast(bytes, message.get("body", b""))
            if not message.get("more_body", False):
                break
        if _calls(body, self._tool):
            response = JSONResponse(
                {"error": "invalid_token", "error_description": "sign in"},
                status_code=401,
                headers={"WWW-Authenticate": self._challenge},
            )
            await response(scope, receive, send)
            return

        async def replay() -> Message:
            return read.pop(0) if read else await receive()

        await self._app(scope, replay, send)


def _calls(body: bytes, tool: str) -> bool:
    try:
        return _ToolCall.model_validate_json(body).params.name == tool
    except ValidationError:
        return False
