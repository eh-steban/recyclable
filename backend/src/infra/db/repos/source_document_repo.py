"""Postgres implementation of the SourceRepo port."""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.domain.exceptions import SourceUrlImmutableError
from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.source import (
    SourceDocument,
    SourceId,
    SourceTextVersion,
)
from src.infra.db.models.source_document import (
    SourceDocumentORM,
    SourceTextVersionORM,
)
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

    def save_text_version(self, version: SourceTextVersion, /) -> None:
        logger.debug(
            "saving source_text_version source_document_id=%s hash=%s",
            version.source_document_id,
            version.source_text_hash,
        )
        stmt = (
            insert(SourceTextVersionORM)
            .values(
                source_document_id=version.source_document_id.value,
                source_text=version.source_text,
                source_text_hash=version.source_text_hash,
                fetched_at=version.fetched_at,
            )
            .on_conflict_do_nothing(
                constraint="uq_source_text_versions_document_hash"
            )
        )
        with translate_repo_exceptions(
            "SourceTextVersion", str(version.source_document_id)
        ):
            _ = self._session.execute(stmt)

    def find_text_versions(
        self, source_id: SourceId
    ) -> list[SourceTextVersion]:
        rows = self._session.execute(
            select(SourceTextVersionORM)
            .where(SourceTextVersionORM.source_document_id == source_id.value)
            .order_by(SourceTextVersionORM.fetched_at)
        ).scalars()
        return [
            SourceTextVersion(
                source_document_id=SourceId(row.source_document_id),
                source_text=row.source_text,
                source_text_hash=row.source_text_hash,
                fetched_at=row.fetched_at,
            )
            for row in rows
        ]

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
