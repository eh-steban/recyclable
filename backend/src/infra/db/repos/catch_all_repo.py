"""Postgres implementation of the CatchAllRepo port."""

import logging

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.domain.knowledge_base.catch_all import CatchAllLine
from src.domain.knowledge_base.source import SourceId
from src.infra.db.models.ingestion import CatchAllLineORM
from src.infra.db.repos._exceptions import translate_repo_exceptions

logger = logging.getLogger(__name__)


class PgCatchAllRepo:
    _session: Session

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, line: CatchAllLine, /) -> None:
        logger.debug(
            "saving catch_all_line source_document_id=%s",
            line.source_document_id,
        )
        changing = {
            "id": line.id,
            "quote": line.quote,
            "batch_id": line.batch_id,
        }
        stmt = (
            insert(CatchAllLineORM)
            .values(
                source_document_id=line.source_document_id.value, **changing
            )
            .on_conflict_do_update(
                index_elements=["source_document_id"], set_=changing
            )
        )
        with translate_repo_exceptions("CatchAllLine", str(line.id)):
            _ = self._session.execute(stmt)

    def find_for_source(self, source_id: SourceId) -> CatchAllLine | None:
        row = self._session.execute(
            select(CatchAllLineORM).where(
                CatchAllLineORM.source_document_id == source_id.value
            )
        ).scalar_one_or_none()
        return None if row is None else self._to_domain(row)

    def find_all(self) -> list[CatchAllLine]:
        rows = self._session.execute(select(CatchAllLineORM)).scalars()
        return [self._to_domain(row) for row in rows]

    @staticmethod
    def _to_domain(row: CatchAllLineORM) -> CatchAllLine:
        return CatchAllLine(
            id=row.id,
            source_document_id=SourceId(row.source_document_id),
            quote=row.quote,
            batch_id=row.batch_id,
        )
