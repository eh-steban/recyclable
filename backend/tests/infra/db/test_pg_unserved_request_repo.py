"""PgUnservedRequestRepo: the unserved-request log, purged after 90 days
(AC-50), read by ingestion as unknown-item misses (D35)."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.domain.ingestion.unserved_search_log import (
    UnservedSearch,
    UnservedSearchLog,
)
from src.domain.retrieval.unserved_request import (
    UnservedReason,
    UnservedRequest,
)
from src.infra.db.models.unserved_request import UnservedRequestORM
from src.infra.db.repos.unserved_request_repo import (
    UNSERVED_RETENTION,
    PgUnservedRequestRepo,
)

_AT = datetime(2026, 9, 1, 12, 0, tzinfo=UTC)
_EXPIRED = _AT + UNSERVED_RETENTION + timedelta(days=1)


def _repo(session: Session, now: datetime) -> PgUnservedRequestRepo:
    return PgUnservedRequestRepo(session, now=lambda: now)


def _request(
    item: str,
    reason: UnservedReason = UnservedReason.UNKNOWN_ITEM,
    location: str | None = "Denver",
    at: datetime = _AT,
) -> UnservedRequest:
    return UnservedRequest(item, location, reason, at)


def _stored(session: Session) -> int:
    return (
        session.scalar(select(func.count()).select_from(UnservedRequestORM))
        or 0
    )


@pytest.mark.integration
def test_record_older_than_90_days_is_purged(db_session: Session) -> None:
    _repo(db_session, _AT).record(_request("tinfoyl"))

    _repo(db_session, _EXPIRED).record(_request("bubble mailer", at=_EXPIRED))

    assert _repo(db_session, _EXPIRED).misses() == [
        UnservedSearch("bubble mailer", "unknown_item")
    ]


@pytest.mark.integration
def test_record_younger_than_90_days_is_kept(db_session: Session) -> None:
    _repo(db_session, _AT).record(_request("tinfoyl"))

    later = _AT + UNSERVED_RETENTION - timedelta(minutes=1)

    assert _repo(db_session, later).misses() == [
        UnservedSearch("tinfoyl", "unknown_item")
    ]


@pytest.mark.integration
def test_expired_record_is_purged_with_no_write_following(
    db_session: Session,
) -> None:
    _repo(db_session, _AT).record(_request("tinfoyl"))
    expired = _repo(db_session, _EXPIRED)

    misses = expired.misses()
    ranked = expired.ranked()

    assert misses == []
    assert ranked.items == ()
    assert ranked.places == ()
    assert _stored(db_session) == 0


@pytest.mark.integration
def test_misses_expose_no_location(db_session: Session) -> None:
    repo = _repo(db_session, _AT)
    repo.record(_request("tinfoyl", location="80202"))

    [miss] = repo.misses()

    assert miss == UnservedSearch("tinfoyl", "unknown_item")
    assert not hasattr(miss, "location")


@pytest.mark.integration
def test_misses_hold_only_unknown_items(db_session: Session) -> None:
    repo = _repo(db_session, _AT)
    for item, reason in (
        ("tinfoyl", UnservedReason.UNKNOWN_ITEM),
        ("aluminum can", UnservedReason.UNSUPPORTED_LOCATION),
        ("plastic film", UnservedReason.INCOMPLETE_ANSWER),
        ("glass jar lid", UnservedReason.PARTLY_UNSERVED),
        ("wet shipping box", UnservedReason.UNCOVERED_QUALIFIER),
    ):
        repo.record(_request(item, reason))
    log: UnservedSearchLog = repo

    assert log.misses() == [UnservedSearch("tinfoyl", "unknown_item")]


@pytest.mark.integration
def test_ranked_counts_items_and_places_most_requested_first(
    db_session: Session,
) -> None:
    repo = _repo(db_session, _AT)
    for item, location in (
        ("tinfoyl", "Denver, CO"),
        ("bubble mailer", "Denver, CO 80202"),
        ("bubble mailer", "80012"),
        ("bubble mailer", None),
    ):
        repo.record(_request(item, location=location))

    ranked = repo.ranked()

    assert ranked.items == (("bubble mailer", 3), ("tinfoyl", 1))
    # A city counts once over its ZIPs.
    assert ranked.places == (("Denver, CO", 2), ("80012", 1))


@pytest.mark.integration
def test_a_full_log_takes_no_more_records(db_session: Session) -> None:
    repo = PgUnservedRequestRepo(db_session, now=lambda: _AT, max_records=2)

    for item in ("tinfoyl", "bubble mailer", "mystery"):
        repo.record(_request(item))

    assert _stored(db_session) == 2
