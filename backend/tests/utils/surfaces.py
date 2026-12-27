"""Ask the app's lookup the same requests over MCP and over the web."""

from collections.abc import Callable, Iterable, Mapping
from contextlib import AbstractContextManager
from itertools import batched

import httpx

from src.api.mcp.server import ItemLookUp
from src.api.rate_limit import RATE_LIMIT
from src.application.answer_cache import AnswerCache
from src.main import create_app
from tests.regression.gold_set import load_gold_set
from tests.utils.mcp_client import answer_of, mcp_session

type Request = Mapping[str, str]
type LookUp = Callable[[AnswerCache], AbstractContextManager[ItemLookUp]]


def gold_requests() -> list[Request]:
    """Every gold question as a lookup request."""
    requests: list[Request] = []
    for question in load_gold_set().questions:
        request = {"item": question.query, "location": question.location}
        if question.provider is not None:
            request["provider"] = question.provider
        requests.append(request)
    return requests


async def ask_web(
    look_up: LookUp, requests: Iterable[Request]
) -> list[httpx.Response]:
    app = create_app(admin_enabled=False, look_up=look_up)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        return [await client.post("/lookup", json=r) for r in requests]


async def ask_mcp(
    look_up: LookUp, requests: Iterable[Request]
) -> list[tuple[bool, object]]:
    """Each call's (isError, content without the notice). Each app takes at most
    the rate limit's calls, so every request is answered."""
    results: list[tuple[bool, object]] = []
    for chunk in batched(requests, RATE_LIMIT, strict=False):
        app = create_app(admin_enabled=False, look_up=look_up)
        async with mcp_session(app) as session:
            for request in chunk:
                result = await session.call_tool("check_item", dict(request))
                results.append(
                    (
                        result.isError,
                        result.structuredContent
                        if result.isError
                        else answer_of(result),
                    )
                )
    return results
