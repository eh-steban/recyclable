"""Source discovery: candidate pages for a place, sorted and weighted (D4).

A candidate is never extracted. Only the owner's approval turns one into a
registered source (AC-97, AC-100).
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import Protocol, Self, override

from src.domain.exceptions import DomainError
from src.domain.ingestion.registered_source import SourceLayer
from src.domain.knowledge_base.jurisdiction import JurisdictionId


@dataclass(frozen=True, slots=True)
class SourceCandidateId:
    value: uuid.UUID

    @override
    def __str__(self) -> str:
        return str(self.value)


class DomainClass(StrEnum):
    GOV = "gov"
    HAULER = "hauler"
    NEWS = "news"
    OTHER = "other"


_TRUST_WEIGHTS = {
    DomainClass.GOV: 3,
    DomainClass.HAULER: 2,
    DomainClass.NEWS: 1,
    DomainClass.OTHER: 0,
}


class CandidateState(StrEnum):
    LISTED = "listed"
    # The fetcher refused the address or could not read it.
    REFUSED = "refused"
    APPROVED = "approved"


class CandidateNotListedError(DomainError):
    """Only a listed candidate can be approved."""


@dataclass(frozen=True, slots=True)
class CandidateSorting:
    official: bool
    layer: SourceLayer
    domain_class: DomainClass


@dataclass(frozen=True, slots=True)
class SourceCandidate:
    """`sorting` is None exactly when the candidate is refused."""

    id: SourceCandidateId
    jurisdiction_id: JurisdictionId
    url: str
    title: str | None
    state: CandidateState
    sorting: CandidateSorting | None
    refusal: str | None
    found_at: datetime

    def __post_init__(self) -> None:
        if not self.url.startswith(("http://", "https://")):
            raise ValueError(f"url must be http or https, got: {self.url!r}")
        refused = self.state is CandidateState.REFUSED
        if refused != (self.sorting is None) or refused != bool(self.refusal):
            raise ValueError(
                "a refused candidate has a refusal and no sorting;"
                + " any other has a sorting and no refusal"
            )

    @classmethod
    def listed(
        cls,
        *,
        id: SourceCandidateId,
        jurisdiction_id: JurisdictionId,
        url: str,
        title: str | None,
        sorting: CandidateSorting,
        found_at: datetime,
    ) -> Self:
        return cls(
            id=id,
            jurisdiction_id=jurisdiction_id,
            url=url,
            title=title,
            state=CandidateState.LISTED,
            sorting=sorting,
            refusal=None,
            found_at=found_at,
        )

    @classmethod
    def refused(
        cls,
        *,
        id: SourceCandidateId,
        jurisdiction_id: JurisdictionId,
        url: str,
        title: str | None,
        refusal: str,
        found_at: datetime,
    ) -> Self:
        return cls(
            id=id,
            jurisdiction_id=jurisdiction_id,
            url=url,
            title=title,
            state=CandidateState.REFUSED,
            sorting=None,
            refusal=refusal,
            found_at=found_at,
        )

    @property
    def trust_weight(self) -> int | None:
        if self.sorting is None:
            return None
        return _TRUST_WEIGHTS[self.sorting.domain_class]

    def approve(self) -> Self:
        if self.state is not CandidateState.LISTED:
            raise CandidateNotListedError(
                f"candidate {self.url} is {self.state}, not listed"
            )
        return replace(self, state=CandidateState.APPROVED)


def rank(candidates: Iterable[SourceCandidate]) -> list[SourceCandidate]:
    """Highest trust weight first, refused last; ties keep their order."""
    return sorted(
        candidates,
        key=lambda c: -1 if c.trust_weight is None else c.trust_weight,
        reverse=True,
    )


# -- ports ---------------------------------------------------------------------


class SearchError(Exception):
    """The web search failed or replied with something unreadable."""


class SortingError(Exception):
    """The sorter failed or replied with something unreadable."""


@dataclass(frozen=True, slots=True)
class SearchHit:
    url: str
    title: str | None


class SourceSearch(Protocol):
    def search(self, query: str) -> list[SearchHit]: ...


@dataclass(frozen=True, slots=True)
class SortRequest:
    """`place` is the display name with its parents, never an id."""

    place: str
    url: str
    title: str | None
    text: str


class CandidateSorter(Protocol):
    def sort(self, request: SortRequest) -> CandidateSorting: ...
