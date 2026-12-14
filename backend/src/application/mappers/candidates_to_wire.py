"""Source candidates -> wire for the admin candidate routes.

Shapes per private/specs/contracts/ingestion-report.md.
"""

from src.api.schemas.admin import CandidatesWire, CandidateWire
from src.application.review_candidates import PlaceCandidates
from src.domain.ingestion.discovery import SourceCandidate


def _candidate(candidate: SourceCandidate) -> CandidateWire:
    sorting = candidate.sorting
    return CandidateWire.model_validate(
        {
            "id": str(candidate.id),
            "url": candidate.url,
            "title": candidate.title,
            "state": candidate.state.value,
            "official": None if sorting is None else sorting.official,
            "layer": None if sorting is None else sorting.layer.value,
            "domain_class": (
                None if sorting is None else sorting.domain_class.value
            ),
            "trust_weight": candidate.trust_weight,
            "refusal": candidate.refusal,
            "found_at": candidate.found_at,
        }
    )


def candidates_to_wire(listing: PlaceCandidates) -> CandidatesWire:
    return CandidatesWire(
        place=listing.place.name,
        candidates=[_candidate(c) for c in listing.candidates],
    )
