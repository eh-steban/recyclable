"""A request the lookup did not serve, kept as usage data (D7, D66).

A record holds the item text, the city or ZIP, the reason and the time,
never a street address or anything naming the caller. The reason tells
demand (an item, place or qualifier to add) apart from broken stored
data.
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

_ZIP = re.compile(r"\b(\d{5})\b")
_WHOLE_ZIP = re.compile(r"(\d{5})(?:-\d{4})?")
_STATE = re.compile(r"[A-Za-z]{2}|(?i:colorado)")
_DIGIT = re.compile(r"\d")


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


def recorded_location(location: str, city: str | None) -> str | None:
    """TR-23: a five-digit ZIP alone when the location holds one; else the
    resolved city's name, or the last comma-separated part with no digit
    that is not a state, or nothing.

    A number opening a comma-separated part is a house number unless it is
    the whole part, so "14500 W Colfax Ave" never yields a ZIP."""
    parts = [part.strip() for part in location.split(",")]
    for part in reversed(parts):
        whole = _WHOLE_ZIP.fullmatch(part)
        if whole is not None:
            return whole.group(1)
        inner = [m for m in _ZIP.finditer(part) if m.start() > 0]
        if inner:
            return inner[-1].group(1)
    if city is not None:
        return city
    return next(
        (
            p
            for p in reversed(parts)
            if p and not _DIGIT.search(p) and not _STATE.fullmatch(p)
        ),
        None,
    )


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
