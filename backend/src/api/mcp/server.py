"""The MCP server: `check_item`, anonymous (D57), and `find_drop_off`,
signed in (D78) and offered only when sign-in is configured (DO-11). Both
only read.

Served by the `mcp` SDK over streamable HTTP, mounted in the API at
`/mcp`. Stateless with JSON responses: each call is one lookup, and no
session state outlives it.
"""

import json
import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

from fastapi.concurrency import run_in_threadpool
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.session import ServerSession
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from starlette.requests import Request

from src.api.mappers.drop_off_to_wire import drop_off_to_wire
from src.api.mappers.item_answer_to_wire import item_answer_to_wire
from src.api.notice import notice
from src.api.rate_limit import RateLimit, client_key
from src.api.request_gate import MAX_BODY_BYTES
from src.api.schemas.drop_off import SignInNeededWire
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
from src.application.find_drop_off import FindDropOff
from src.domain.drop_off.site import Point
from src.domain.retrieval.layered_answer import ItemLookup

logger = logging.getLogger(__name__)

MCP_PATH = "/mcp"


class ItemLookUp(Protocol):
    def execute(
        self, item: str, location: str, provider: str | None = None
    ) -> ItemLookup: ...


# Opens a lookup on its own read-only session, closed when the call ends.
LookUpProvider = Callable[[], AbstractContextManager[ItemLookUp]]

_NOTICE_USE = (
    " The first time you answer from this tool, tell the person what `notice`"
    " says and give its links. Link the source of each rule or place you give."
)

_DESCRIPTION = (
    "What to do with an item in a Colorado city or ZIP, optionally with"
    " the hauler: each layer's rule (state, local) with its quote, source"
    " and dated label, which layer decides, and the action; the candidates"
    " for a vague item; the candidate places for a ZIP spanning several;"
    " the closest known items for one not found; or a refusal with its"
    " reason. Each carries how the item was read. Codes, not prose, besides"
    " the notice."
    " One item per call: for a thing whose parts differ, such as a glass jar"
    " with a metal lid, call once for each part."
)


FIND_DROP_OFF = "find_drop_off"
_AUTH_HEADER = "authorization"
_DROP_OFF_DESCRIPTION = (
    "The nearest places near Denver that take an item the carts do not, such"
    " as a couch, mattress, tire, paint or electronics, and any service that"
    " collects it from home. Needs the person to sign in, which is where they"
    " share a ZIP code or location; never ask them for it. Use it when they"
    " ask where to take something, after check_item, with one plain item per"
    " call. Each place has its"
    " address, straight-line distance, limits, and the quote and source that"
    " say it takes the item; `reviewed` false means nobody has checked the"
    " list yet, so tell them to call ahead. No places means none is known,"
    " not that none exists."
)


@dataclass(frozen=True, slots=True)
class DropOffTool:
    use_case: FindDropOff
    # The person's point from an `Authorization` header; None when there is
    # no valid sign-in.
    location_of: Callable[[str | None], Point | None]


def build_mcp_server(
    look_up: LookUpProvider,
    client_ip_header: str = "",
    drop_off: DropOffTool | None = None,
) -> FastMCP:
    server = FastMCP(
        name="recyclable",
        stateless_http=True,
        json_response=True,
        streamable_http_path=MCP_PATH,
        max_request_body_size=MAX_BODY_BYTES,
        # Reached through other host names than localhost, so the SDK's
        # localhost-only host check would refuse real clients.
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
        return _result({**wire, "notice": notice()})

    server.add_tool(
        check_item,
        name="check_item",
        title="Check an item",
        description=_DESCRIPTION + _NOTICE_USE,
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
    )
    if drop_off is not None:
        _add_find_drop_off(server, drop_off, rate_limit, client_ip_header)
    return server


def _add_find_drop_off(
    server: FastMCP,
    drop_off: DropOffTool,
    rate_limit: RateLimit,
    client_ip_header: str,
) -> None:
    async def find_drop_off(
        item: str, ctx: Context[ServerSession, object, Request]
    ) -> CallToolResult:
        request = ctx.request_context.request
        if not rate_limit.allow(client_key(request, client_ip_header)):
            logger.info("find_drop_off: rate_limited")
            return _result(
                RateLimitedWire(
                    limit=rate_limit.limit,
                    window_seconds=rate_limit.window_seconds,
                ).model_dump(),
                is_error=True,
            )
        if len(item) > MAX_ITEM_LEN:
            logger.info("find_drop_off: item_too_long item_len=%d", len(item))
            return _result(ItemTooLongWire().model_dump(), is_error=True)
        header = None if request is None else request.headers.get(_AUTH_HEADER)
        person = drop_off.location_of(header)
        if person is None:
            return _result(SignInNeededWire().model_dump(), is_error=True)
        try:
            answer = await run_in_threadpool(
                drop_off.use_case.execute, item, person
            )
            wire = drop_off_to_wire(answer).model_dump(mode="json")
        except Exception:
            # The SDK would put the exception text in the public result.
            logger.exception("find_drop_off: failed item_len=%d", len(item))
            return _result(LookupFailedWire().model_dump(), is_error=True)
        logger.info(
            "find_drop_off: kind=%s places=%d", answer.kind, len(answer.sites)
        )
        return _result({**wire, "notice": notice()})

    server.add_tool(
        find_drop_off,
        name=FIND_DROP_OFF,
        title="Find a drop-off place",
        description=_DROP_OFF_DESCRIPTION + _NOTICE_USE,
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
    )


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
