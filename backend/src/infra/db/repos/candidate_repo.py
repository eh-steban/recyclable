"""PgCandidateRepo: the CandidateRepo port over `discovery_candidates`."""

import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from src.domain.ingestion.discovery import (
    CandidateSorting,
    CandidateState,
    DomainClass,
    SourceCandidate,
    SourceCandidateId,
)
from src.domain.ingestion.registered_source import SourceLayer
from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.infra.db.models.discovery import DiscoveryCandidateORM
from src.infra.db.repos._exceptions import translate_repo_exceptions

logger = logging.getLogger(__name__)


class PgCandidateRepo:
    _session: Session

    def __init__(self, session: Session) -> None:
        self._session = session

    def next_candidate_id(self) -> SourceCandidateId:
        return SourceCandidateId(uuid.uuid4())

    def save_candidate(self, candidate: SourceCandidate, /) -> None:
        logger.debug(
            "saving discovery_candidate url=%s state=%s",
            candidate.url,
            candidate.state,
        )
        sorting = candidate.sorting
        stmt = (
            insert(DiscoveryCandidateORM)
            .values(
                id=candidate.id.value,
                jurisdiction_id=candidate.jurisdiction_id.value,
                url=candidate.url,
                title=candidate.title,
                state=candidate.state.value,
                official=None if sorting is None else sorting.official,
                layer=None if sorting is None else sorting.layer.value,
                domain_class=(
                    None if sorting is None else sorting.domain_class.value
                ),
                refusal=candidate.refusal,
                found_at=candidate.found_at,
            )
            .on_conflict_do_update(
                index_elements=["id"],
                set_={"state": candidate.state.value, "updated_at": func.now()},
            )
        )
        with translate_repo_exceptions("SourceCandidate", candidate.url):
            _ = self._session.execute(stmt)

    def find_candidate(
        self, candidate_id: SourceCandidateId
    ) -> SourceCandidate | None:
        row = self._session.get(DiscoveryCandidateORM, candidate_id.value)
        return None if row is None else _to_domain(row)

    def find_candidates(
        self, jurisdiction_id: JurisdictionId
    ) -> list[SourceCandidate]:
        rows = self._session.scalars(
            select(DiscoveryCandidateORM)
            .where(
                DiscoveryCandidateORM.jurisdiction_id == jurisdiction_id.value
            )
            .order_by(DiscoveryCandidateORM.seq)
        )
        return [_to_domain(row) for row in rows]


def _to_domain(row: DiscoveryCandidateORM) -> SourceCandidate:
    sorting = (
        None
        if row.official is None or row.layer is None or row.domain_class is None
        else CandidateSorting(
            official=row.official,
            layer=SourceLayer(row.layer),
            domain_class=DomainClass(row.domain_class),
        )
    )
    return SourceCandidate(
        id=SourceCandidateId(row.id),
        jurisdiction_id=JurisdictionId(row.jurisdiction_id),
        url=row.url,
        title=row.title,
        state=CandidateState(row.state),
        sorting=sorting,
        refusal=row.refusal,
        found_at=row.found_at,
    )
