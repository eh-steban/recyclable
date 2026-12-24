"""ReviewCandidates: the ranked list, and approval into a registered source
(AC-98, AC-100)."""

import uuid
from datetime import UTC, datetime
from typing import final

import pytest

from src.application.register_source import RegisterSource
from src.application.review_candidates import (
    ApproveCandidateCommand,
    ReviewCandidates,
)
from src.domain.exceptions import EntityNotFoundError, SourceLayerPlaceError
from src.domain.ingestion.discovery import (
    CandidateNotListedError,
    CandidateSorting,
    CandidateState,
    DomainClass,
    SourceCandidate,
    SourceCandidateId,
)
from src.domain.ingestion.registered_source import SourceLayer
from src.domain.knowledge_base.jurisdiction import (
    Jurisdiction,
    JurisdictionType,
)
from tests.utils.builders.knowledge_base import make_jurisdiction
from tests.utils.fakes.discovery import MemCandidateRepo
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo
from tests.utils.fakes.source_repo import MemSourceRepo

_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
_PAGE = "https://www.denvergov.org/recycle"
_STATE_PAGE = "https://cdphe.colorado.gov/recycling"


@final
class _Review:
    def __init__(self, *, with_state: bool = True) -> None:
        self.jurisdictions = MemJurisdictionRepo()
        self.colorado = make_jurisdiction(
            name="Colorado", slug="colorado-us", type=JurisdictionType.STATE
        )
        self.denver = make_jurisdiction(
            parent_id=self.colorado.id if with_state else None
        )
        self.jurisdictions.save(self.colorado)
        self.jurisdictions.save(self.denver)
        self.candidates = MemCandidateRepo()
        self.ingestion = MemIngestionRepo()
        self.use_case = ReviewCandidates(
            jurisdiction_repo=self.jurisdictions,
            candidate_repo=self.candidates,
            register=RegisterSource(
                jurisdiction_repo=self.jurisdictions,
                ingestion_repo=self.ingestion,
                source_repo=MemSourceRepo(),
            ),
        )

    def listed(
        self,
        url: str = _PAGE,
        layer: SourceLayer = SourceLayer.LOCAL,
        domain_class: DomainClass = DomainClass.GOV,
    ) -> SourceCandidate:
        candidate = SourceCandidate.listed(
            id=SourceCandidateId(uuid.uuid4()),
            jurisdiction_id=self.denver.id,
            url=url,
            title="Recycling",
            sorting=CandidateSorting(
                official=True, layer=layer, domain_class=domain_class
            ),
            found_at=_AT,
        )
        self.candidates.save_candidate(candidate)
        return candidate

    def approve(
        self, candidate: SourceCandidate, pages: str | None = None
    ) -> SourceCandidate:
        return self.use_case.approve(
            ApproveCandidateCommand(
                candidate_id=candidate.id, region="Colorado", pages=pages
            )
        )


def _registered_place(review: _Review, url: str) -> Jurisdiction | None:
    source = review.ingestion.find_registered_source_by_url(url)
    assert source is not None
    return review.jurisdictions.find_by_id(source.jurisdiction_id)


def test_the_list_names_the_place_and_ranks_its_candidates() -> None:
    review = _Review()
    news = review.listed(
        "https://news.example/a", domain_class=DomainClass.NEWS
    )
    gov = review.listed()

    listing = review.use_case.list("denver-co-us")

    assert listing.place == review.denver
    assert listing.candidates == [gov, news]


def test_listing_an_unknown_place_is_refused() -> None:
    with pytest.raises(EntityNotFoundError):
        _ = _Review().use_case.list("nowhere")


def test_approving_registers_the_candidate_at_its_layer_and_region() -> None:
    review = _Review()
    candidate = review.listed()

    approved = review.approve(candidate, pages="2-3")

    assert approved.state is CandidateState.APPROVED
    assert review.candidates.find_candidate(candidate.id) == approved
    source = review.ingestion.find_registered_source_by_url(_PAGE)
    assert source is not None
    assert source.jurisdiction_id == review.denver.id
    assert source.layer is SourceLayer.LOCAL
    assert source.region == "Colorado"
    assert source.pages == "2-3"


def test_approving_a_drop_off_sites_page_marks_the_source() -> None:
    review = _Review()
    candidate = review.listed()

    _ = review.use_case.approve(
        ApproveCandidateCommand(
            candidate_id=candidate.id, region="Colorado", drop_off=True
        )
    )

    source = review.ingestion.find_registered_source_by_url(_PAGE)
    assert source is not None
    assert source.drop_off


def test_approving_a_page_set_in_columns_marks_the_source() -> None:
    review = _Review()
    candidate = review.listed()

    _ = review.use_case.approve(
        ApproveCandidateCommand(
            candidate_id=candidate.id, region="Colorado", in_columns=True
        )
    )

    source = review.ingestion.find_registered_source_by_url(_PAGE)
    assert source is not None
    assert source.in_columns


def test_a_state_layer_candidate_registers_to_the_state_above() -> None:
    review = _Review()
    candidate = review.listed(_STATE_PAGE, layer=SourceLayer.STATE)

    _ = review.approve(candidate)

    assert _registered_place(review, _STATE_PAGE) == review.colorado


def test_a_state_layer_candidate_with_no_state_above_is_refused() -> None:
    review = _Review(with_state=False)
    candidate = review.listed(_STATE_PAGE, layer=SourceLayer.STATE)

    with pytest.raises(SourceLayerPlaceError):
        _ = review.approve(candidate)

    assert review.ingestion.sources == {}
    assert review.candidates.find_candidate(candidate.id) == candidate


def test_an_approved_candidate_cannot_be_approved_again() -> None:
    review = _Review()
    candidate = review.listed()
    _ = review.approve(candidate)

    with pytest.raises(CandidateNotListedError):
        _ = review.approve(candidate)


def test_a_refused_candidate_is_never_registered() -> None:
    review = _Review()
    refused = SourceCandidate.refused(
        id=SourceCandidateId(uuid.uuid4()),
        jurisdiction_id=review.denver.id,
        url=_PAGE,
        title=None,
        refusal="refused: 127.0.0.1 is a loopback address",
        found_at=_AT,
    )
    review.candidates.save_candidate(refused)

    with pytest.raises(CandidateNotListedError):
        _ = review.approve(refused)

    assert review.ingestion.sources == {}


def test_approving_an_unknown_candidate_is_refused() -> None:
    review = _Review()

    with pytest.raises(EntityNotFoundError):
        _ = review.use_case.approve(
            ApproveCandidateCommand(
                candidate_id=SourceCandidateId(uuid.uuid4()),
                region="Colorado",
            )
        )
