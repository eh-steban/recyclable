"""CandidateRepo port: the source candidates discovery found."""

from typing import Protocol

from src.domain.ingestion.discovery import SourceCandidate, SourceCandidateId
from src.domain.knowledge_base.jurisdiction import JurisdictionId


class CandidateRepo(Protocol):
    def next_candidate_id(self) -> SourceCandidateId: ...

    def save_candidate(self, candidate: SourceCandidate, /) -> None:
        """Insert, or update the candidate's state by its id."""
        ...

    def find_candidate(
        self, candidate_id: SourceCandidateId
    ) -> SourceCandidate | None: ...

    def find_candidates(
        self, jurisdiction_id: JurisdictionId
    ) -> list[SourceCandidate]:
        """The place's candidates, in the order they were found."""
        ...
