"""Postgres implementation of the SourceRepo port."""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.domain.exceptions import SourceUrlImmutableError
from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.source import SourceDocument, SourceId
from src.infra.db.models.source_document import SourceDocumentORM
from src.infra.db.repos._exceptions import translate_repo_exceptions

logger = logging.getLogger(__name__)


class PgSourceDocumentRepo:
    _session: Session

    def __init__(self, session: Session) -> None:
        self._session = session

    # ------------------------------------------------------------------
    # Port surface
    # ------------------------------------------------------------------

    def next_identity(self) -> SourceId:
        """Mint a fresh SourceId (application-generated UUID)."""
        return SourceId(uuid.uuid4())

    def save(self, source: SourceDocument) -> None:
        """Insert, or update the row with this id; its address never changes.

        Raises SourceUrlImmutableError when the id is stored at another
        address (INV-DATA-003), and DuplicateAggregateError when another
        source is stored at this address.
        """
        logger.debug("saving source_document url=%s", source.url)
        stored_url = self._session.execute(
            select(SourceDocumentORM.url).where(
                SourceDocumentORM.id == source.id.value
            )
        ).scalar_one_or_none()
        if stored_url is not None and stored_url != source.url:
            raise SourceUrlImmutableError(
                str(source.id), stored_url, source.url
            )
        stmt = (
            insert(SourceDocumentORM)
            .values(
                id=source.id.value,
                jurisdiction_id=source.jurisdiction_id.value,
                url=source.url,
                title=source.title,
                authority_level=source.authority_level,
                fetched_at=source.fetched_at,
                effective_date=source.effective_date,
                source_text=source.source_text,
                source_text_hash=source.source_text_hash,
                last_reviewed_at=source.last_reviewed_at,
            )
            .on_conflict_do_update(
                index_elements=["id"],
                set_={
                    "title": source.title,
                    "authority_level": source.authority_level,
                    "fetched_at": source.fetched_at,
                    "effective_date": source.effective_date,
                    "source_text": source.source_text,
                    "source_text_hash": source.source_text_hash,
                    "last_reviewed_at": source.last_reviewed_at,
                },
                # Only update on a new text or a new read (AC-19).
                where=(
                    (
                        SourceDocumentORM.source_text_hash
                        != source.source_text_hash
                    )
                    | (SourceDocumentORM.fetched_at != source.fetched_at)
                ),
            )
        )
        with translate_repo_exceptions("SourceDocument", str(source.id)):
            _ = self._session.execute(stmt)

    def find_by_id(self, source_id: SourceId) -> SourceDocument | None:
        logger.debug("find_by_id source_id=%s", source_id)
        row = self._session.get(SourceDocumentORM, source_id.value)
        if row is None:
            return None
        return self._to_domain(row)

    def find_by_url(self, url: str) -> SourceDocument | None:
        logger.debug("find_by_url url=%s", url)
        stmt = select(SourceDocumentORM).where(SourceDocumentORM.url == url)
        row = self._session.execute(stmt).scalar_one_or_none()
        return None if row is None else self._to_domain(row)

    def find_for_jurisdiction(
        self, jurisdiction_id: JurisdictionId
    ) -> list[SourceDocument]:
        logger.debug(
            "find_for_jurisdiction jurisdiction_id=%s", jurisdiction_id
        )
        stmt = select(SourceDocumentORM).where(
            SourceDocumentORM.jurisdiction_id == jurisdiction_id.value
        )
        rows = self._session.execute(stmt).scalars().all()
        return [self._to_domain(row) for row in rows]

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _to_domain(row: SourceDocumentORM) -> SourceDocument:
        return SourceDocument(
            id=SourceId(row.id),
            jurisdiction_id=JurisdictionId(row.jurisdiction_id),
            url=row.url,
            title=row.title,
            authority_level=row.authority_level,
            fetched_at=row.fetched_at,
            source_text=row.source_text,
            source_text_hash=row.source_text_hash,
            effective_date=row.effective_date,
            last_reviewed_at=row.last_reviewed_at,
        )
