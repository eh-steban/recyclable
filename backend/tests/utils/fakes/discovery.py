"""Fakes for the discovery ports: candidates, web search and the sorter."""

import uuid
from collections.abc import Mapping
from typing import final

from src.domain.ingestion.discovery import (
    CandidateSorting,
    DomainClass,
    SearchHit,
    SortRequest,
    SourceCandidate,
    SourceCandidateId,
)
from src.domain.ingestion.registered_source import SourceLayer
from src.domain.knowledge_base.jurisdiction import JurisdictionId


class MemCandidateRepo:
    def __init__(self) -> None:
        self.candidates: dict[uuid.UUID, SourceCandidate] = {}

    def next_candidate_id(self) -> SourceCandidateId:
        return SourceCandidateId(uuid.uuid4())

    def save_candidate(self, candidate: SourceCandidate, /) -> None:
        self.candidates[candidate.id.value] = candidate

    def find_candidate(
        self, candidate_id: SourceCandidateId
    ) -> SourceCandidate | None:
        return self.candidates.get(candidate_id.value)

    def find_candidates(
        self, jurisdiction_id: JurisdictionId
    ) -> list[SourceCandidate]:
        return [
            c
            for c in self.candidates.values()
            if c.jurisdiction_id == jurisdiction_id
        ]


@final
class FakeSourceSearch:
    """Returns fixed hits for every query and records the queries."""

    def __init__(self, hits: list[SearchHit]) -> None:
        self._hits = hits
        self.queries: list[str] = []

    def search(self, query: str) -> list[SearchHit]:
        self.queries.append(query)
        return list(self._hits)


_LOCAL_OTHER = CandidateSorting(
    official=False, layer=SourceLayer.LOCAL, domain_class=DomainClass.OTHER
)


@final
class FakeCandidateSorter:
    """Sorts each address as listed, else as an unofficial local page."""

    def __init__(self, sortings: Mapping[str, CandidateSorting]) -> None:
        self._sortings = sortings
        self.requests: list[SortRequest] = []

    def sort(self, request: SortRequest) -> CandidateSorting:
        self.requests.append(request)
        return self._sortings.get(request.url, _LOCAL_OTHER)
