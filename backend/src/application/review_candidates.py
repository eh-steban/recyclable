"""ReviewCandidates: a place's ranked candidates, and approving one into a
registered source through RegisterSource (AC-98, AC-100).

A state-layer candidate registers to the nearest state among the place
and its parents, so its rules are the state's layer (INV-PROD-002).
"""

import logging
from dataclasses import dataclass

from src.application.register_source import (
    RegisterSource,
    RegisterSourceCommand,
)
from src.domain.exceptions import EntityNotFoundError, SourceLayerPlaceError
from src.domain.ingestion.candidate_repo import CandidateRepo
from src.domain.ingestion.discovery import (
    CandidateNotListedError,
    SourceCandidate,
    SourceCandidateId,
    rank,
)
from src.domain.ingestion.registered_source import SourceLayer
from src.domain.knowledge_base.jurisdiction import (
    Jurisdiction,
    JurisdictionType,
)
from src.domain.knowledge_base.jurisdiction_repo import JurisdictionRepo

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ApproveCandidateCommand:
    candidate_id: SourceCandidateId
    region: str
    pages: str | None = None
    drop_off: bool = False
    in_columns: bool = False


@dataclass(frozen=True, slots=True)
class PlaceCandidates:
    place: Jurisdiction
    candidates: list[SourceCandidate]


class ReviewCandidates:
    _jurisdiction_repo: JurisdictionRepo
    _candidate_repo: CandidateRepo
    _register: RegisterSource

    def __init__(
        self,
        *,
        jurisdiction_repo: JurisdictionRepo,
        candidate_repo: CandidateRepo,
        register: RegisterSource,
    ) -> None:
        self._jurisdiction_repo = jurisdiction_repo
        self._candidate_repo = candidate_repo
        self._register = register

    def list(self, place_slug: str) -> PlaceCandidates:
        place = self._jurisdiction_repo.find_by_slug(place_slug)
        if place is None:
            raise EntityNotFoundError("Jurisdiction", place_slug)
        return self._listing(place)

    def list_for(self, candidate: SourceCandidate) -> PlaceCandidates:
        """The candidates of the place discovery found `candidate` for."""
        return self._listing(self._place(candidate))

    def _listing(self, place: Jurisdiction) -> PlaceCandidates:
        return PlaceCandidates(
            place=place,
            candidates=rank(self._candidate_repo.find_candidates(place.id)),
        )

    def _place(self, candidate: SourceCandidate) -> Jurisdiction:
        place = self._jurisdiction_repo.find_by_id(candidate.jurisdiction_id)
        if place is None:
            raise EntityNotFoundError(
                "Jurisdiction", str(candidate.jurisdiction_id)
            )
        return place

    def approve(self, command: ApproveCandidateCommand) -> SourceCandidate:
        candidate = self._candidate_repo.find_candidate(command.candidate_id)
        if candidate is None:
            raise EntityNotFoundError(
                "SourceCandidate", str(command.candidate_id)
            )
        approved = candidate.approve()
        sorting = approved.sorting
        if sorting is None:
            raise CandidateNotListedError(f"{candidate.url} is unsorted")
        target = self._registration_place(
            self._place(candidate), sorting.layer, candidate.url
        )
        source = self._register.execute(
            RegisterSourceCommand(
                url=candidate.url,
                place_slug=target.slug,
                layer=sorting.layer,
                region=command.region,
                pages=command.pages,
                drop_off=command.drop_off,
                in_columns=command.in_columns,
            )
        )
        self._candidate_repo.save_candidate(approved)
        logger.info(
            "review_candidates: approved candidate=%s source=%s place=%s",
            candidate.id,
            source.id,
            target.slug,
        )
        return approved

    def _registration_place(
        self, place: Jurisdiction, layer: SourceLayer, url: str
    ) -> Jurisdiction:
        if layer is SourceLayer.LOCAL:
            return place
        state = next(
            (
                p
                for p in self._jurisdiction_repo.find_layers(place.slug)
                if p.type is JurisdictionType.STATE
            ),
            None,
        )
        if state is None:
            raise SourceLayerPlaceError(url, place.slug, place.type)
        return state
