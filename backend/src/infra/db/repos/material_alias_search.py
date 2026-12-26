# pyright: reportAny=false
# reportAny disabled here: SQLAlchemy Row results from .all() are typed as
# Any at runtime. The explicit float() cast makes the conversion safe;
# suppressing the warning is consistent with the pattern in
# infra/db/repos/answer_audit_record_repo.py.
"""PgMaterialAliasSearch -- pg_trgm similarity query adapter.

Implements the MaterialAliasSearch port from
src/domain/knowledge_base/material_normalizer.py.

Runs the per-material max trigram similarity query against
material_aliases using the pg_trgm word_similarity() function.
"""

import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.material import MaterialId
from src.infra.db.models.material_alias import MaterialAliasORM
from src.infra.db.repos.material_repo import on_place

logger = logging.getLogger(__name__)


class PgMaterialAliasSearch:
    """Postgres-backed MaterialAliasSearch: pg_trgm similarity query.

    Groups aliases by material_id and returns MAX(similarity) per
    material, ordered descending. Returns only materials with
    similarity > 0.

    The weight column in material_aliases is intentionally ignored --
    this adapter reads only alias text and the similarity score.
    """

    _session: Session

    def __init__(self, session: Session) -> None:
        self._session = session

    def search(
        self, query_text: str, place: JurisdictionId | None = None
    ) -> list[tuple[MaterialId, float]]:
        """Return per-material MAX(similarity) tuples, ordered descending;
        given a place, of its materials only.

        Requires pg_trgm extension (migration 0004).
        """
        logger.debug("PgMaterialAliasSearch.search: query=%r", query_text)
        # word_similarity (not similarity): the alias is a short phrase and
        # query_text is a full sentence, so we score the alias against its
        # best-matching extent of the query rather than the whole query --
        # plain similarity() dilutes below the normalizer trust threshold.
        sim_col = func.word_similarity(MaterialAliasORM.alias, query_text)
        max_sim = func.max(sim_col).label("max_sim")
        stmt = (
            select(
                MaterialAliasORM.material_id,
                max_sim,
            )
            .group_by(MaterialAliasORM.material_id)
            .having(func.max(sim_col) > 0)
            .order_by(max_sim.desc())
        )
        if place is not None:
            stmt = stmt.where(MaterialAliasORM.material_id.in_(on_place(place)))
        rows = self._session.execute(stmt).all()
        # Row is (material_id: uuid.UUID, max_sim: Decimal|float).
        return [(MaterialId(row[0]), float(row[1])) for row in rows]
