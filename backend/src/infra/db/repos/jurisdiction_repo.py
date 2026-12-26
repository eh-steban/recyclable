"""Postgres implementation of the JurisdictionRepo port."""

import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.domain.knowledge_base.jurisdiction import (
    Jurisdiction,
    JurisdictionId,
    JurisdictionType,
    SupportedStatus,
)
from src.infra.db.models.jurisdiction import JurisdictionORM
from src.infra.db.repos._exceptions import translate_repo_exceptions

logger = logging.getLogger(__name__)


class PgJurisdictionRepo:
    _session: Session

    def __init__(self, session: Session) -> None:
        self._session = session

    # ------------------------------------------------------------------
    # Port surface
    # ------------------------------------------------------------------

    def next_identity(self) -> JurisdictionId:
        """Mint a fresh JurisdictionId (application-generated UUID)."""
        return JurisdictionId(uuid.uuid4())

    def save(self, jurisdiction: Jurisdiction) -> None:
        logger.debug("saving jurisdiction slug=%s", jurisdiction.slug)
        parent = jurisdiction.parent_id
        parent_id = parent.value if parent is not None else None
        stmt = (
            insert(JurisdictionORM)
            .values(
                id=jurisdiction.id.value,
                name=jurisdiction.name,
                slug=jurisdiction.slug,
                type=jurisdiction.type.value,
                country=jurisdiction.country,
                supported_status=jurisdiction.supported_status.value,
                help_url=jurisdiction.help_url,
                parent_id=parent_id,
                created_at=jurisdiction.created_at,
                updated_at=jurisdiction.updated_at,
            )
            .on_conflict_do_update(
                index_elements=["slug"],
                set_={
                    "name": jurisdiction.name,
                    "type": jurisdiction.type.value,
                    "country": jurisdiction.country,
                    "supported_status": jurisdiction.supported_status.value,
                    "help_url": jurisdiction.help_url,
                    "parent_id": parent_id,
                    # Only bump updated_at when content actually changed.
                    "updated_at": func.now(),
                },
                where=(
                    (JurisdictionORM.name != jurisdiction.name)
                    | (JurisdictionORM.type != jurisdiction.type.value)
                    | (JurisdictionORM.country != jurisdiction.country)
                    | (
                        JurisdictionORM.supported_status
                        != jurisdiction.supported_status.value
                    )
                    | (JurisdictionORM.help_url != jurisdiction.help_url)
                    | JurisdictionORM.parent_id.is_distinct_from(parent_id)
                ),
            )
        )
        with translate_repo_exceptions("Jurisdiction", str(jurisdiction.id)):
            _ = self._session.execute(stmt)

    def find_by_id(
        self, jurisdiction_id: JurisdictionId
    ) -> Jurisdiction | None:
        logger.debug("find_by_id jurisdiction_id=%s", jurisdiction_id)
        row = self._session.get(JurisdictionORM, jurisdiction_id.value)
        if row is None:
            return None
        return self._to_domain(row)

    def find_by_slug(self, slug: str) -> Jurisdiction | None:
        logger.debug("find_by_slug slug=%s", slug)
        stmt = select(JurisdictionORM).where(JurisdictionORM.slug == slug)
        row = self._session.execute(stmt).scalar_one_or_none()
        if row is None:
            return None
        return self._to_domain(row)

    def find_layers(self, slug: str) -> list[Jurisdiction]:
        logger.debug("find_layers slug=%s", slug)
        layers: list[Jurisdiction] = []
        place = self.find_by_slug(slug)
        while place is not None and place.id not in {p.id for p in layers}:
            layers.append(place)
            parent_id = place.parent_id
            place = None if parent_id is None else self.find_by_id(parent_id)
        return layers

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _to_domain(row: JurisdictionORM) -> Jurisdiction:
        return Jurisdiction(
            id=JurisdictionId(row.id),
            name=row.name,
            slug=row.slug,
            type=JurisdictionType(row.type),
            country=row.country,
            supported_status=SupportedStatus(row.supported_status),
            created_at=row.created_at,
            updated_at=row.updated_at,
            help_url=row.help_url,
            parent_id=(
                JurisdictionId(row.parent_id)
                if row.parent_id is not None
                else None
            ),
        )
