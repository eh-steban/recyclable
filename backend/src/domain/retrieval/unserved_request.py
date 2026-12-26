"""A request the lookup did not serve, kept as usage data (D7, D66).

A record holds the item text, the city, state and ZIP, the reason and
the time, never a street address or anything naming the caller. The
reason tells demand (an item, place or qualifier to add) apart from
broken stored data.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from src.domain.retrieval.evaluated_answer import (
    NoEvaluation,
    NoEvaluationReason,
)
from src.domain.retrieval.layered_answer import (
    Candidates,
    LayeredAnswer,
    NoteCode,
    PlaceCandidates,
)

_ENDING_ZIP = re.compile(r"\s(\d{5})(?:-\d{4})?$")
_WHOLE_ZIP = re.compile(r"(\d{5})(?:-\d{4})?")


class UnservedReason(StrEnum):
    """Why the lookup did not serve a request, one cause each
    (INV-PROD-005):

    - UNKNOWN_ITEM: no material matches the item text.
    - UNCOVERED_ITEM: no current rule on the place's layers covers the
      item (NO_EVIDENCE): a source to add, not an alias.
    - UNSUPPORTED_LOCATION: the location is no Colorado place.
    - UNCOVERED_QUALIFIER: a known qualifier no rule on the place's layers
      names.
    - STATUS_NOT_STATED: the item's only rules state no accepted status
      (D69).
    - INCOMPLETE_ANSWER: the stored data behind the answer is broken, so
      the completeness check refused it (D66).
    - PARTLY_UNSERVED: answered for the base item, with a word left
      unrecognized (AC-59).
    """

    UNKNOWN_ITEM = "unknown_item"
    UNCOVERED_ITEM = "uncovered_item"
    UNSUPPORTED_LOCATION = "unsupported_location"
    UNCOVERED_QUALIFIER = "uncovered_qualifier"
    STATUS_NOT_STATED = "status_not_stated"
    INCOMPLETE_ANSWER = "incomplete_answer"
    PARTLY_UNSERVED = "partly_unserved"


_REFUSALS: dict[NoEvaluationReason, UnservedReason] = {
    NoEvaluationReason.UNCERTAIN_MATERIAL: UnservedReason.UNKNOWN_ITEM,
    NoEvaluationReason.NO_EVIDENCE: UnservedReason.UNCOVERED_ITEM,
    NoEvaluationReason.OUT_OF_JURISDICTION: (
        UnservedReason.UNSUPPORTED_LOCATION
    ),
    NoEvaluationReason.UNCOVERED_QUALIFIER: (
        UnservedReason.UNCOVERED_QUALIFIER
    ),
    NoEvaluationReason.STATUS_NOT_STATED: UnservedReason.STATUS_NOT_STATED,
    NoEvaluationReason.INCOMPLETE_ANSWER: UnservedReason.INCOMPLETE_ANSWER,
}


def unserved_reason(
    outcome: LayeredAnswer | Candidates | PlaceCandidates | NoEvaluation,
) -> UnservedReason | None:
    """The reason a lookup's outcome went unserved, or None when it was
    served. Candidates are not recorded: each candidate carries its own
    answer (D13, D22)."""
    if isinstance(outcome, NoEvaluation):
        return _REFUSALS.get(outcome.reason)
    if isinstance(outcome, LayeredAnswer) and any(
        note.code is NoteCode.UNVERIFIED_WORD for note in outcome.notes
    ):
        return UnservedReason.PARTLY_UNSERVED
    return None


def recorded_location(location: str, place: str | None) -> str | None:
    """TR-23: the known city and state a location names, `place`, and its
    five-digit ZIP, as "Austin, TX 78701"; whichever it holds, or nothing.
    Other text may be a street or a person (D105, D111).

    A number anywhere but the end of a comma-separated part may be a house
    number, so "14500 W Colfax Ave" never yields a ZIP."""
    parts = [part.strip() for part in location.split(",")]
    for part in reversed(parts):
        whole = _WHOLE_ZIP.fullmatch(part)
        if whole is not None:
            return _joined(place, whole.group(1))
        ending = _ENDING_ZIP.search(part)
        if ending is not None:
            return _joined(place, ending.group(1))
    return place


def _joined(place: str | None, zip_code: str) -> str:
    return zip_code if place is None else f"{place} {zip_code}"


@dataclass(frozen=True, slots=True)
class UnservedRequest:
    item: str
    location: str | None
    reason: UnservedReason
    requested_at: datetime


class UnservedRequestLog(Protocol):
    def record(self, request: UnservedRequest, /) -> None: ...


@dataclass(frozen=True, slots=True)
class UnservedRanking:
    """Each item and each place with how often it went unserved, most
    requested first (AC-51)."""

    items: tuple[tuple[str, int], ...]
    places: tuple[tuple[str, int], ...]
