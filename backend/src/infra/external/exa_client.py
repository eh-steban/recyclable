"""ExaSearch: the SourceSearch adapter over Exa's search API (D4).

Asks for addresses and titles only, never page contents: every read of a
candidate goes through the target-restricted fetcher (INV-LLM-006).
"""

import http.client
import json
import logging
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from typing import Final, cast

from src.domain.ingestion.discovery import SearchError, SearchHit

logger = logging.getLogger(__name__)

EXA_SEARCH_URL: Final = "https://api.exa.ai/search"
EXA_TIMEOUT_S: Final = 30.0
NUM_RESULTS: Final = 10
_ERROR_DETAIL_CHARS: Final = 400

type Send = Callable[[urllib.request.Request, float], bytes]


def _urlopen(request: urllib.request.Request, timeout: float) -> bytes:
    opened = cast(
        http.client.HTTPResponse,
        urllib.request.urlopen(request, timeout=timeout),
    )
    with opened as response:
        return response.read()


def _hit(raw: object) -> SearchHit:
    entry = cast(Mapping[str, object], raw)
    url = entry["url"]
    title = entry.get("title")
    if not isinstance(url, str):
        raise TypeError(f"url is not text: {url!r}")
    return SearchHit(url=url, title=title if isinstance(title, str) else None)


class ExaSearch:
    _key: str
    _send: Send

    def __init__(self, api_key: str, *, send: Send = _urlopen) -> None:
        if not api_key.strip():
            raise SearchError("EXA_API_KEY is not set")
        self._key = api_key.strip()
        self._send = send

    def search(self, query: str) -> list[SearchHit]:
        request = urllib.request.Request(
            EXA_SEARCH_URL,
            data=json.dumps(
                {"query": query, "numResults": NUM_RESULTS, "type": "auto"}
            ).encode(),
            method="POST",
            headers={
                "x-api-key": self._key,
                "Content-Type": "application/json",
            },
        )
        started = time.monotonic()
        try:
            body = self._send(request, EXA_TIMEOUT_S)
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:_ERROR_DETAIL_CHARS].decode(
                "utf-8", errors="replace"
            )
            raise SearchError(f"HTTP {exc.code}: {detail}") from exc
        except (
            urllib.error.URLError,
            http.client.HTTPException,
            OSError,
        ) as exc:
            raise SearchError(f"cannot reach Exa: {exc!r}") from exc
        try:
            results = cast(Mapping[str, object], json.loads(body))["results"]
            hits = [_hit(raw) for raw in cast(Sequence[object], results)]
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise SearchError(f"unreadable reply: {exc!r}") from exc
        logger.info(
            "exa: searched hits=%d duration_s=%.1f",
            len(hits),
            time.monotonic() - started,
        )
        return hits
