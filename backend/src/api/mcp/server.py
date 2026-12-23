"""The anonymous MCP server: one read-only tool, `check_item` (D57).

Served by the `mcp` SDK over streamable HTTP, mounted in the API at
`/mcp`. Stateless with JSON responses: each call is one lookup, and no
session state outlives it.
"""

import json
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Protocol

from fastapi.concurrency import run_in_threadpool
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.session import ServerSession
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from starlette.requests import Request

from src.api.schemas.item_answer import (
    MAX_ITEM_LEN,
    MAX_LOCATION_LEN,
    MAX_PROVIDER_LEN,
    ItemTooLongWire,
    LocationTooLongWire,
    LookupFailedWire,
    ProviderTooLongWire,
    RateLimitedWire,
)
from src.application.mappers.item_answer_to_wire import item_answer_to_wire
from src.domain.retrieval.layered_answer import ItemLookup

logger = logging.getLogger(__name__)

MCP_PATH = "/mcp"

# Lookups one client address may make per window (D26).
RATE_LIMIT = 30
RATE_WINDOW_SECONDS = 60
# All callers together, so a shared or missing address cannot take the
# tool down for everyone, nor many addresses overload it.
GLOBAL_RATE_LIMIT = 600


class ItemLookUp(Protocol):
    def execute(
        self, item: str, location: str, provider: str | None = None
    ) -> ItemLookup: ...


# Opens a lookup on its own read-only session, closed when the call ends.
LookUpProvider = Callable[[], AbstractContextManager[ItemLookUp]]

_DESCRIPTION = (
    "What to do with an item in a Colorado city or ZIP, optionally with"
    " the hauler: each layer's rule (state, local) with its quote, source"
    " and dated label, which layer decides, and the action; the candidates"
    " for a vague item; the candidate places for a ZIP spanning several;"
    " the closest known items for one not found; or a refusal with its"
    " reason. Each carries how the item was read. Codes only, no prose."
    " One item per call: for a thing whose parts differ, such as a glass jar"
    " with a metal lid, call once for each part."
)


class RateLimit:
    """A sliding window of calls per client address, held in memory only:
    no address is stored or logged (D19, D26, AC-40)."""

    def __init__(
        self,
        limit: int = RATE_LIMIT,
        window_seconds: int = RATE_WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        global_limit: int = GLOBAL_RATE_LIMIT,
    ) -> None:
        self.limit: int = limit
        self._global_limit: int = global_limit
        self._all_calls: deque[float] = deque()
        self.window_seconds: int = window_seconds
        self._clock: Callable[[], float] = clock
        self._calls: dict[str, deque[float]] = {}
        self._lock: threading.Lock = threading.Lock()

    def allow(self, client: str) -> bool:
        now = self._clock()
        cutoff = now - self.window_seconds
        with self._lock:
            # Forget idle addresses, so memory holds only the last window's.
            for idle in [
                c for c, calls in self._calls.items() if calls[-1] <= cutoff
            ]:
                del self._calls[idle]
            calls = self._calls.get(client, deque())
            while calls and calls[0] <= cutoff:
                _ = calls.popleft()
            while self._all_calls and self._all_calls[0] <= cutoff:
                _ = self._all_calls.popleft()
            if (
                len(calls) >= self.limit
                or len(self._all_calls) >= self._global_limit
            ):
                return False
            calls.append(now)
            # Stored only once allowed: a rejected caller leaves no empty
            # window for the sweep above to read.
            self._calls[client] = calls
            self._all_calls.append(now)
            return True


def build_mcp_server(
    look_up: LookUpProvider, client_ip_header: str = ""
) -> FastMCP:
    server = FastMCP(
        name="recyclable",
        stateless_http=True,
        json_response=True,
        streamable_http_path=MCP_PATH,
        # Anonymous and read-only over public data, reached through other
        # host names than localhost, so the SDK's localhost-only host check
        # would refuse real clients.
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        ),
    )

    rate_limit = RateLimit()

    async def check_item(
        item: str,
        location: str,
        ctx: Context[ServerSession, object, Request],
        provider: str | None = None,
    ) -> CallToolResult:
        request = ctx.request_context.request
        if not rate_limit.allow(client_key(request, client_ip_header)):
            logger.info("check_item: rate_limited")
            return _result(
                RateLimitedWire(
                    limit=rate_limit.limit,
                    window_seconds=rate_limit.window_seconds,
                ).model_dump(),
                is_error=True,
            )
        if len(item) > MAX_ITEM_LEN:
            logger.info("check_item: item_too_long item_len=%d", len(item))
            return _result(ItemTooLongWire().model_dump(), is_error=True)
        if len(location) > MAX_LOCATION_LEN:
            logger.info(
                "check_item: location_too_long location_len=%d", len(location)
            )
            return _result(LocationTooLongWire().model_dump(), is_error=True)
        if provider is not None and len(provider) > MAX_PROVIDER_LEN:
            logger.info(
                "check_item: provider_too_long provider_len=%d", len(provider)
            )
            return _result(ProviderTooLongWire().model_dump(), is_error=True)
        try:
            result = await run_in_threadpool(
                _look_up, look_up, item, location, provider
            )
            wire = item_answer_to_wire(result).model_dump(mode="json")
        except Exception:
            # The SDK would put the exception text in the public result.
            logger.exception(
                "check_item: lookup_failed item_len=%d location_len=%d",
                len(item),
                len(location),
            )
            return _result(LookupFailedWire().model_dump(), is_error=True)
        return _result(wire)

    server.add_tool(
        check_item,
        name="check_item",
        description=_DESCRIPTION,
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
    )
    return server


def client_key(request: Request | None, client_ip_header: str) -> str:
    """The caller's address: the edge's header when one is configured
    and set, else the socket peer. Headers a caller can write, such as
    X-Forwarded-For, are never read. Calls with no address share one
    window."""
    if request is None:
        return ""
    if client_ip_header:
        edge = request.headers.get(client_ip_header, "").strip()
        if edge:
            return edge
    return "" if request.client is None else request.client.host


def _look_up(
    look_up: LookUpProvider, item: str, location: str, provider: str | None
) -> ItemLookup:
    with look_up() as use_case:
        return use_case.execute(item, location, provider)


def _result(
    content: dict[str, object], *, is_error: bool = False
) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(content))],
        structuredContent=content,
        isError=is_error,
    )
