"""PgUnservedRequestRepo: the unserved-request log over
`unserved_requests` (D66).

Every read and write first purges the records past retention, so an
expired record is never read even when no write follows it (AC-50,
TR-24). The caller commits.
"""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, String, delete, func, insert, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from src.domain.ingestion.unserved_search_log import UnservedSearch
from src.domain.retrieval.unserved_request import (
    UnservedRanking,
    UnservedReason,
    UnservedRequest,
)
from src.infra.db.models.unserved_request import UnservedRequestORM

logger = logging.getLogger(__name__)

# The privacy promise to anonymous callers (AC-50).
UNSERVED_RETENTION = timedelta(days=90)
# Anonymous callers write this table, so it stops growing before it could
# fill the database (about 50 MB).
MAX_UNSERVED = 100_000


class PgUnservedRequestRepo:
    def __init__(
        self,
        session: Session,
        now: Callable[[], datetime],
        max_records: int = MAX_UNSERVED,
    ) -> None:
        self._session: Session = session
        self._max_records: int = max_records
        self._now: Callable[[], datetime] = now

    def record(self, request: UnservedRequest, /) -> None:
        self._purge()
        stored = self._session.scalar(
            select(func.count()).select_from(UnservedRequestORM)
        )
        if stored is not None and stored >= self._max_records:
            logger.warning("unserved_request skipped: the log is full")
            return
        _ = self._session.execute(
            insert(UnservedRequestORM).values(
                item=request.item,
                location=request.location,
                reason=request.reason.value,
                requested_at=request.requested_at,
            )
        )
        logger.info(
            "unserved_request recorded: reason=%s item_len=%d",
            request.reason,
            len(request.item),
        )

    def misses(self) -> list[UnservedSearch]:
        """Searches that found no material (ingestion D35): a broken-data
        or place refusal names no alias to propose."""
        self._purge()
        rows = self._session.execute(
            select(UnservedRequestORM.item, UnservedRequestORM.reason)
            .where(UnservedRequestORM.reason == UnservedReason.UNKNOWN_ITEM)
            .order_by(UnservedRequestORM.requested_at, UnservedRequestORM.id)
        )
        return [UnservedSearch(item, reason) for item, reason in rows]

    def ranked(self) -> UnservedRanking:
        self._purge()
        return UnservedRanking(
            items=self._counts(UnservedRequestORM.item),
            # A city counts once, whichever of its ZIPs came with it.
            places=self._counts(
                func.regexp_replace(
                    UnservedRequestORM.location, r" \d{5}$", "", type_=String
                )
            ),
        )

    def _counts[T: str | None](
        self, column: ColumnElement[T] | InstrumentedAttribute[T]
    ) -> tuple[tuple[str, int], ...]:
        count = func.count().label("count")
        rows = self._session.execute(
            select(column, count)
            .where(column.is_not(None))
            .group_by(column)
            .order_by(count.desc(), column)
        ).all()
        return tuple((text, n) for text, n in rows if text is not None)

    def _purge(self) -> None:
        cutoff = self._now() - UNSERVED_RETENTION
        purged = self._session.scalars(
            delete(UnservedRequestORM)
            .where(UnservedRequestORM.requested_at < cutoff)
            .returning(UnservedRequestORM.id)
        ).all()
        if purged:
            logger.info("unserved_request purged: count=%d", len(purged))
