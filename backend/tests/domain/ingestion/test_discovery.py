"""Source candidates: their trust weight, ranking and approval (D4)."""

import uuid
from datetime import UTC, datetime

import pytest

from src.domain.ingestion.discovery import (
    CandidateNotListedError,
    CandidateSorting,
    CandidateState,
    DomainClass,
    SourceCandidate,
    SourceCandidateId,
    rank,
)
from src.domain.ingestion.registered_source import SourceLayer
from src.domain.knowledge_base.jurisdiction import JurisdictionId

_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
_PLACE = JurisdictionId(uuid.uuid4())


def _listed(url: str, domain_class: DomainClass) -> SourceCandidate:
    return SourceCandidate.listed(
        id=SourceCandidateId(uuid.uuid4()),
        jurisdiction_id=_PLACE,
        url=url,
        title=None,
        sorting=CandidateSorting(
            official=False, layer=SourceLayer.LOCAL, domain_class=domain_class
        ),
        found_at=_AT,
    )


def _refused(url: str) -> SourceCandidate:
    return SourceCandidate.refused(
        id=SourceCandidateId(uuid.uuid4()),
        jurisdiction_id=_PLACE,
        url=url,
        title=None,
        refusal="refused address 127.0.0.1",
        found_at=_AT,
    )


@pytest.mark.parametrize(
    ("domain_class", "weight"),
    [
        (DomainClass.GOV, 3),
        (DomainClass.HAULER, 2),
        (DomainClass.NEWS, 1),
        (DomainClass.OTHER, 0),
    ],
)
def test_the_trust_weight_follows_the_domain_class(
    domain_class: DomainClass, weight: int
) -> None:
    assert _listed("https://a.example", domain_class).trust_weight == weight


def test_a_refused_candidate_has_no_sorting_and_no_weight() -> None:
    candidate = _refused("https://a.example")

    assert candidate.state is CandidateState.REFUSED
    assert candidate.sorting is None
    assert candidate.trust_weight is None


def test_ranking_puts_gov_over_hauler_over_news_and_refused_last() -> None:
    news = _listed("https://news.example", DomainClass.NEWS)
    refused = _refused("https://refused.example")
    gov = _listed("https://denvergov.org", DomainClass.GOV)
    hauler = _listed("https://hauler.example", DomainClass.HAULER)

    ranked = rank([news, refused, gov, hauler])

    assert [c.url for c in ranked] == [
        gov.url,
        hauler.url,
        news.url,
        refused.url,
    ]


def test_approving_a_listed_candidate_marks_it_approved() -> None:
    candidate = _listed("https://denvergov.org", DomainClass.GOV)

    approved = candidate.approve()

    assert approved.state is CandidateState.APPROVED
    assert approved.sorting == candidate.sorting


def test_a_refused_candidate_cannot_be_approved() -> None:
    with pytest.raises(CandidateNotListedError):
        _ = _refused("https://a.example").approve()


def test_an_approved_candidate_cannot_be_approved_again() -> None:
    approved = _listed("https://a.example", DomainClass.GOV).approve()

    with pytest.raises(CandidateNotListedError):
        _ = approved.approve()


def test_a_candidate_address_must_be_http_or_https() -> None:
    with pytest.raises(ValueError, match="http"):
        _ = _listed("file:///etc/passwd", DomainClass.GOV)
