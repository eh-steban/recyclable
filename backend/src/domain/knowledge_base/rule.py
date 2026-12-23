"""Rule entity and its typed identity Value."""

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import override

from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.material import MaterialId
from src.domain.knowledge_base.source import SourceId

# ---------------------------------------------------------------------------
# Typed identity Value
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RuleId:
    """Typed identity Value for Rule."""

    value: uuid.UUID

    @override
    def __str__(self) -> str:
        return str(self.value)


# ---------------------------------------------------------------------------
# Standard Types
# ---------------------------------------------------------------------------


class Disposition(StrEnum):
    CURBSIDE_RECYCLE = "curbside_recycle"
    DROPOFF = "dropoff"
    COMPOST = "compost"
    LANDFILL = "landfill"
    HAZARDOUS_WASTE = "hazardous_waste"
    DONATE = "donate"
    UNKNOWN = "unknown"


class AcceptedStatus(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    CONDITIONAL = "conditional"
    UNKNOWN = "unknown"


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


# ---------------------------------------------------------------------------
# Entity
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StepSource:
    """Another page of the rule's place that one of its steps is quoted
    from (D66)."""

    step: str
    source_document_id: SourceId


@dataclass(frozen=True, slots=True)
class Rule:
    """Rule aggregate root.

    Encodes a recycling rule for a specific (jurisdiction, material) tuple.
    References other aggregates by typed id -- never by object reference
    (aggregates.md Principle 4).

    INV-AUTH-002: only a rule neither replaced (superseded_by) nor
    retired (retired_at) is current; both are kept.
    INV-DATA-002: at most one current rule per (jurisdiction, material,
    qualifier, effective_from); `qualifier` tells apart two lines on one
    material, as "up to 5 gallons" and "over 5 gallons" (D43).
    INV-DATA-001: `extraction_id` is the rule proposal an approval wrote
    it from; only a hand-seeded rule has none.
    """

    id: RuleId
    jurisdiction_id: JurisdictionId
    material_id: MaterialId
    disposition: Disposition
    accepted_status: AcceptedStatus
    source_document_id: SourceId
    source_quote: str
    preparation_steps: tuple[str, ...] = field(default_factory=tuple)
    exceptions: tuple[str, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)
    confidence: Confidence = Confidence.HIGH
    effective_from: date | None = None
    qualifier: str | None = None
    superseded_by: RuleId | None = None
    extraction_id: uuid.UUID | None = None
    retired_at: datetime | None = None
    # Only the steps not quoted from the rule's own source.
    step_sources: tuple[StepSource, ...] = ()

    def __post_init__(self) -> None:
        if any(s.step not in self.preparation_steps for s in self.step_sources):
            raise ValueError("a step source names one of the rule's steps")
        if not self.source_quote:
            raise ValueError("source_quote must be non-empty")


def qualifier_key(qualifier: str | None) -> str | None:
    """A qualifier as rules are matched on it: case and spacing ignored."""
    if qualifier is None:
        return None
    return " ".join(qualifier.casefold().split()) or None
