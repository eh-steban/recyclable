"""The anonymous `check_item` tool's rate limit, kept in memory (D18, D26)."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime

import pytest
from fastapi import FastAPI
from mcp import ClientSession
from mcp.types import CallToolResult
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session
from starlette.requests import Request

from src.api.deps import get_place_directory
from src.api.rate_limit import RateLimit, client_key
from src.application.answer_cache import AnswerCache
from src.application.look_up_item import LookUpItem
from src.domain.knowledge_base.material_normalizer import (
    MaterialNormalizerService,
)
from src.domain.retrieval.layered_answer import ItemLookup
from src.domain.retrieval.us_places import UsPlaces
from src.infra.db.repos.catch_all_repo import PgCatchAllRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.repos.material_alias_search import PgMaterialAliasSearch
from src.infra.db.repos.material_repo import PgMaterialRepo
from src.infra.db.repos.rule_repo import PgRuleRepo
from src.infra.db.repos.source_document_repo import PgSourceDocumentRepo
from src.main import create_app
from tests.api.test_mcp_check_item import DENVER_CAN
from tests.utils.fakes.unserved_request_log import MemUnservedRequestLog
from tests.utils.mcp_client import mcp_session

LIMIT = 30
# What the in-process transport reports as the caller's address.
CALLER = "127.0.0.1"


class _CountingLookUp:
    def __init__(self) -> None:
        self.calls: int = 0

    def execute(
        self, item: str, location: str, provider: str | None = None
    ) -> ItemLookup:
        self.calls += 1
        return DENVER_CAN


def _app(look_up: _CountingLookUp) -> FastAPI:
    @contextmanager
    def provide(_cache: AnswerCache) -> Generator[_CountingLookUp]:
        yield look_up

    return create_app(admin_enabled=False, look_up=provide)


async def _call(session: ClientSession) -> CallToolResult:
    return await session.call_tool(
        "check_item", {"item": "aluminum can", "location": "Denver"}
    )


async def test_anonymous_call_within_limit_is_answered() -> None:
    look_up = _CountingLookUp()

    async with mcp_session(_app(look_up)) as session:
        results = [await _call(session) for _ in range(LIMIT)]

    assert [r.isError for r in results] == [False] * LIMIT
    assert all(
        r.structuredContent is not None
        and r.structuredContent["kind"] == "answer"
        for r in results
    )
    assert look_up.calls == LIMIT


async def test_call_past_limit_is_rejected_with_no_answer() -> None:
    look_up = _CountingLookUp()

    async with mcp_session(_app(look_up)) as session:
        for _ in range(LIMIT):
            _ = await _call(session)
        rejected = await _call(session)

    assert rejected.isError is True
    assert rejected.structuredContent == {
        "error": "rate_limited",
        "limit": LIMIT,
        "window_seconds": 60,
    }
    assert look_up.calls == LIMIT


def _snapshot(session: Session) -> dict[str, list[str]]:
    """Every row of every table, as text."""
    tables = inspect(session.connection()).get_table_names()
    return {
        table: sorted(
            str(row)
            for row in session.execute(text(f'SELECT * FROM "{table}"'))
        )
        for table in tables
    }


@pytest.mark.integration
async def test_rate_limited_calls_leave_every_table_unchanged(
    db_session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    @contextmanager
    def provide(cache: AnswerCache) -> Generator[LookUpItem]:
        yield LookUpItem(
            us_places=UsPlaces({}),
            jurisdiction_repo=PgJurisdictionRepo(db_session),
            rule_repo=PgRuleRepo(db_session),
            source_repo=PgSourceDocumentRepo(db_session),
            catch_all_repo=PgCatchAllRepo(db_session),
            place_directory=get_place_directory(),
            material_normalizer=MaterialNormalizerService(
                alias_search=PgMaterialAliasSearch(db_session),
                material_lookup=PgMaterialRepo(db_session),
            ),
            today=lambda: date(2026, 12, 14),
            answer_cache=cache,
            unserved_log=MemUnservedRequestLog(),
            now=lambda: datetime(2026, 12, 14, 9, 30, tzinfo=UTC),
        )

    before = _snapshot(db_session)
    caplog.set_level("DEBUG")

    async with mcp_session(
        create_app(admin_enabled=False, look_up=provide)
    ) as session:
        results = [await _call(session) for _ in range(LIMIT + 1)]

    assert results[-1].isError is True
    assert _snapshot(db_session) == before
    assert CALLER not in caplog.text


def test_call_after_the_window_passes_is_allowed_again() -> None:
    now = [0.0]
    limit = RateLimit(limit=2, window_seconds=60, clock=lambda: now[0])
    assert [limit.allow(CALLER) for _ in range(3)] == [True, True, False]
    assert limit.allow("10.0.0.9") is True

    now[0] = 60.0

    assert limit.allow(CALLER) is True


def _request(headers: dict[str, str], peer: str = "10.1.2.3") -> Request:
    return Request(
        {
            "type": "http",
            "headers": [
                (k.lower().encode(), v.encode()) for k, v in headers.items()
            ],
            "client": (peer, 443),
        }
    )


def test_edge_header_names_the_caller_when_configured() -> None:
    request = _request({"X-Real-IP": "203.0.113.7"})

    assert client_key(request, "X-Real-IP") == "203.0.113.7"


def test_caller_headers_are_ignored_when_no_edge_header_is_configured() -> None:
    request = _request(
        {"X-Real-IP": "203.0.113.7", "X-Forwarded-For": "198.51.100.1"}
    )

    assert client_key(request, "") == "10.1.2.3"


def test_forwarded_for_is_never_read_in_place_of_the_edge_header() -> None:
    request = _request({"X-Forwarded-For": "198.51.100.1"})

    assert client_key(request, "X-Real-IP") == "10.1.2.3"


@pytest.mark.parametrize(
    ("address", "key"),
    [
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:bbbb::9", "2001:db8:1:2::/64"),
        ("2001:db8:1:3::1", "2001:db8:1:3::/64"),
        ("::ffff:203.0.113.7", "203.0.113.7"),
        ("not an address", "not an address"),
    ],
)
def test_one_ipv6_connection_is_one_caller(address: str, key: str) -> None:
    request = _request({"X-Real-IP": address})

    assert client_key(request, "X-Real-IP") == key


def test_global_cap_rejects_new_callers_once_reached() -> None:
    limit = RateLimit(
        limit=2, window_seconds=60, clock=lambda: 0.0, global_limit=3
    )

    assert [limit.allow(c) for c in ("a", "b", "c", "d")] == [
        True,
        True,
        True,
        False,
    ]


def test_a_caller_refused_by_the_global_cap_does_not_break_later_calls() -> (
    None
):
    now = [0.0]
    limit = RateLimit(
        limit=2, window_seconds=60, clock=lambda: now[0], global_limit=1
    )
    assert [limit.allow("a"), limit.allow("b")] == [True, False]

    now[0] = 61.0

    assert [limit.allow("c"), limit.allow("b")] == [True, False]
