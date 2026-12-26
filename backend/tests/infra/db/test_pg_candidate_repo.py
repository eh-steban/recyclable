"""PgCandidateRepo round trips: listed, refused and approved candidates."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import Session

from src.domain.exceptions import DuplicateAggregateError
from src.domain.ingestion.discovery import (
    CandidateSorting,
    DomainClass,
    SourceCandidate,
)
from src.domain.ingestion.registered_source import SourceLayer
from src.domain.knowledge_base.jurisdiction import Jurisdiction
from src.infra.db.repos.candidate_repo import PgCandidateRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from tests.utils.builders.knowledge_base import make_jurisdiction

_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
_SORTING = CandidateSorting(
    official=True, layer=SourceLayer.STATE, domain_class=DomainClass.GOV
)


def _place(session: Session) -> Jurisdiction:
    place = make_jurisdiction(slug=f"place-{uuid.uuid4().hex[:8]}")
    PgJurisdictionRepo(session).save(place)
    session.flush()
    return place


def _listed(
    repo: PgCandidateRepo, place: Jurisdiction, url: str
) -> SourceCandidate:
    return SourceCandidate.listed(
        id=repo.next_candidate_id(),
        jurisdiction_id=place.id,
        url=url,
        title="Recycling",
        sorting=_SORTING,
        found_at=_AT,
    )


@pytest.mark.integration
def test_a_listed_candidate_round_trips(db_session: Session) -> None:
    repo = PgCandidateRepo(db_session)
    place = _place(db_session)
    candidate = _listed(repo, place, "https://cdphe.colorado.gov/recycle")

    repo.save_candidate(candidate)

    assert repo.find_candidate(candidate.id) == candidate
    assert repo.find_candidates(place.id) == [candidate]


@pytest.mark.integration
def test_a_refused_candidate_round_trips(db_session: Session) -> None:
    repo = PgCandidateRepo(db_session)
    place = _place(db_session)
    refused = SourceCandidate.refused(
        id=repo.next_candidate_id(),
        jurisdiction_id=place.id,
        url="https://intranet.example/",
        title=None,
        refusal="refused: 10.0.0.5 is a private address",
        found_at=_AT,
    )

    repo.save_candidate(refused)

    assert repo.find_candidate(refused.id) == refused


@pytest.mark.integration
def test_saving_an_approved_candidate_updates_its_state(
    db_session: Session,
) -> None:
    repo = PgCandidateRepo(db_session)
    place = _place(db_session)
    candidate = _listed(repo, place, "https://www.denvergov.org/recycle")
    repo.save_candidate(candidate)

    repo.save_candidate(candidate.approve())

    assert repo.find_candidates(place.id) == [candidate.approve()]


@pytest.mark.integration
def test_one_candidate_per_place_and_address(db_session: Session) -> None:
    repo = PgCandidateRepo(db_session)
    place = _place(db_session)
    url = "https://www.denvergov.org/recycle"
    repo.save_candidate(_listed(repo, place, url))

    with pytest.raises(DuplicateAggregateError):
        repo.save_candidate(_listed(repo, place, url))


@pytest.mark.integration
def test_candidates_list_in_the_order_they_were_found(
    db_session: Session,
) -> None:
    repo = PgCandidateRepo(db_session)
    place = _place(db_session)
    urls = [f"https://site{n}.example/" for n in range(3)]
    for url in urls:
        repo.save_candidate(_listed(repo, place, url))

    assert [c.url for c in repo.find_candidates(place.id)] == urls
