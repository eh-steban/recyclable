"""The anonymous MCP server: one read-only tool, `check_item` (D57).

Served by the `mcp` SDK over streamable HTTP, mounted in the API at
`/mcp`. Stateless with JSON responses: each call is one lookup, and no
session state outlives it.
"""

import json
import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Protocol

from fastapi.concurrency import run_in_threadpool
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ToolAnnotations

from src.api.schemas.item_answer import (
    MAX_ITEM_LEN,
    MAX_LOCATION_LEN,
    MAX_PROVIDER_LEN,
    ItemTooLongWire,
    LocationTooLongWire,
    LookupFailedWire,
    ProviderTooLongWire,
)
from src.application.mappers.item_answer_to_wire import item_answer_to_wire
from src.domain.retrieval.layered_answer import ItemLookup

logger = logging.getLogger(__name__)

MCP_PATH = "/mcp"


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
)


def build_mcp_server(look_up: LookUpProvider) -> FastMCP:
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

    async def check_item(
        item: str, location: str, provider: str | None = None
    ) -> CallToolResult:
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
