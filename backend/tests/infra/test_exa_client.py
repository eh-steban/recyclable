"""The Exa search adapter, against a stubbed HTTP layer."""

import http.client
import io
import json
import urllib.error
import urllib.request
from collections.abc import Callable

import pytest

from src.domain.ingestion.discovery import SearchError, SearchHit
from src.infra.external.exa_client import EXA_SEARCH_URL, ExaSearch

type _Send = Callable[[urllib.request.Request, float], bytes]


def _replying(body: bytes, sent: list[urllib.request.Request]) -> _Send:
    def send(request: urllib.request.Request, _timeout: float) -> bytes:
        sent.append(request)
        return body

    return send


def _failing(exc: Exception) -> _Send:
    def send(_request: urllib.request.Request, _timeout: float) -> bytes:
        raise exc

    return send


def test_a_query_goes_out_keyed_and_hits_come_back() -> None:
    sent: list[urllib.request.Request] = []
    reply = {
        "results": [
            {"url": "https://www.denvergov.org/recycle", "title": "Recycle"},
            {"url": "https://news.example/a", "title": None, "id": "x"},
        ]
    }

    hits = ExaSearch(
        "key", send=_replying(json.dumps(reply).encode(), sent)
    ).search("Denver recycling")

    assert hits == [
        SearchHit(url="https://www.denvergov.org/recycle", title="Recycle"),
        SearchHit(url="https://news.example/a", title=None),
    ]
    [request] = sent
    assert request.full_url == EXA_SEARCH_URL
    assert request.get_header("X-api-key") == "key"
    data = request.data
    assert isinstance(data, bytes)
    payload = json.loads(data)
    assert payload["query"] == "Denver recycling"
    assert "contents" not in payload


def test_a_missing_key_is_refused() -> None:
    with pytest.raises(SearchError, match="EXA_API_KEY"):
        _ = ExaSearch("  ")


def test_an_http_error_is_a_search_error() -> None:
    error = urllib.error.HTTPError(
        EXA_SEARCH_URL,
        401,
        "Unauthorized",
        http.client.HTTPMessage(),
        io.BytesIO(b"bad key"),
    )

    with pytest.raises(SearchError, match="401"):
        _ = ExaSearch("key", send=_failing(error)).search("q")


def test_an_unreachable_service_is_a_search_error() -> None:
    with pytest.raises(SearchError):
        _ = ExaSearch(
            "key", send=_failing(urllib.error.URLError("no route"))
        ).search("q")


@pytest.mark.parametrize(
    "body", [b"not json", b"{}", b'{"results": [{"title": "no url"}]}']
)
def test_an_unreadable_reply_is_a_search_error(body: bytes) -> None:
    with pytest.raises(SearchError):
        _ = ExaSearch("key", send=_replying(body, [])).search("q")
