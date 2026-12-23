"""The layered answer: each covering layer's statement, which layer
decides, the action, and coded notes; the candidates a vague item gives;
and how the item was read (contract: item-answer.md v1).

The answer carries no prose; every quote and URL is copied from a stored
rule, catch-all line or source (INV-LLM-002).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Literal

from src.domain.knowledge_base.material import Material
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition, Rule
from src.domain.knowledge_base.source import SourceDocument, SourceId
from src.domain.retrieval.evaluated_answer import NoEvaluation


class Layer(StrEnum):
    STATE = "state"
    LOCAL = "local"


class AnswerStatus(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    CONDITIONAL = "conditional"
    CONFLICTED = "conflicted"
    NOT_CONFIRMED = "not_confirmed"


class DateLabel(StrEnum):
    EFFECTIVE = "effective"
    VERIFIED_ON = "verified_on"


class NoteCode(StrEnum):
    NOT_CONFIRMED = "not_confirmed"
    STATE_REQUIRES_COLLECTION = "state_requires_collection"
    CITY_HELP = "city_help"
    TIEBREAK_FOLLOWED = "tiebreak_followed"
    OPTIONS = "options"
    UNVERIFIED_WORD = "unverified_word"
    BASIS = "basis"
    PROGRAM_MAY_DIFFER = "program_may_differ"
    LEFT_TO_CITY = "left_to_city"
    HAULER_MAY_DIFFER = "hauler_may_differ"


# Where an item goes, in the words of the answer (Reference data).
DispositionWord = Literal[
    "recycling",
    "drop-off",
    "compost",
    "trash",
    "hazardous waste",
    "donation",
]


@dataclass(frozen=True, slots=True)
class PlaceRef:
    name: str
    slug: str


@dataclass(frozen=True, slots=True)
class MaterialRef:
    name: str
    slug: str


@dataclass(frozen=True, slots=True)
class SourceRef:
    title: str
    url: str


@dataclass(frozen=True, slots=True)
class StepCitation:
    """A step quoted from another page than its rule. `source` is None only
    where none is stored; `check_complete` refuses such an answer."""

    step: str
    source: SourceRef | None


@dataclass(frozen=True, slots=True)
class Action:
    """Where the item goes, as a disposition word (Reference data), with
    the rule's preparation steps."""

    disposition: DispositionWord
    preparation_steps: tuple[str, ...] = ()
    step_sources: tuple[StepCitation, ...] = ()


@dataclass(frozen=True, slots=True)
class LayerStatement:
    """One cited rule or catch-all line of one layer.

    `quote`, `source` and `date` are None only where the stored data
    cannot ground the statement; `check_complete` refuses such an answer.
    `status` is None only on a catch-all line that does not decide.
    """

    layer: Layer
    place: PlaceRef
    material: MaterialRef | None
    status: AcceptedStatus | None
    quote: str | None
    source: SourceRef | None
    date_label: DateLabel | None
    date: date | None
    catch_all: bool
    action: Action | None


@dataclass(frozen=True, slots=True)
class Note:
    """A coded note; the fields its code uses are set, the rest None."""

    code: NoteCode
    by: date | None = None
    url: str | None = None
    rule: str | None = None
    layer: Layer | None = None
    word: str | None = None
    material: MaterialRef | None = None


@dataclass(frozen=True, slots=True)
class LayeredAnswer:
    place: PlaceRef
    status: AnswerStatus
    deciding_layer: Layer | None
    layers: tuple[LayerStatement, ...]
    action: Action | None
    notes: tuple[Note, ...] = ()


@dataclass(frozen=True, slots=True)
class Candidate:
    """One reading of a vague item: a material, or one qualified rule's
    line on it, with the answer it gives (D13, TR-16)."""

    material: MaterialRef
    qualifier: str | None
    outcome: LayeredAnswer | NoEvaluation


@dataclass(frozen=True, slots=True)
class Candidates:
    place: PlaceRef
    candidates: tuple[Candidate, ...]


@dataclass(frozen=True, slots=True)
class PlaceCandidates:
    """The places a ZIP spans; none is chosen (AC-35, D22)."""

    places: tuple[PlaceRef, ...]


@dataclass(frozen=True, slots=True)
class LayerReading:
    """The material one layer matched, and the alias it matched by; None
    when it matched the material's own name or by similarity."""

    layer: Layer
    material: MaterialRef
    alias: str | None


@dataclass(frozen=True, slots=True)
class Reading:
    """How the item was read (AC-26)."""

    item: str
    layers: tuple[LayerReading, ...] = ()
    qualifiers: tuple[str, ...] = ()
    unrecognized: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ItemLookup:
    reading: Reading
    outcome: LayeredAnswer | Candidates | PlaceCandidates | NoEvaluation


@dataclass(frozen=True, slots=True)
class MatchedRule:
    """A current rule with the material the item matched on its layer."""

    rule: Rule
    material: Material


@dataclass(frozen=True, slots=True)
class LayerRules:
    """One layer's place and its matched rules."""

    place: PlaceRef
    rules: tuple[MatchedRule, ...]


# The disposition words on the wire (Reference data); `unknown` has none.
DISPOSITION_WORDS: Mapping[Disposition, DispositionWord] = {
    Disposition.CURBSIDE_RECYCLE: "recycling",
    Disposition.DROPOFF: "drop-off",
    Disposition.COMPOST: "compost",
    Disposition.LANDFILL: "trash",
    Disposition.HAZARDOUS_WASTE: "hazardous waste",
    Disposition.DONATE: "donation",
}


def source_ref(source: SourceDocument | None) -> SourceRef | None:
    return None if source is None else SourceRef(source.title, source.url)


def action_of(
    rule: Rule, sources: Mapping[SourceId, SourceDocument]
) -> Action | None:
    """The rule's own action; none when its disposition is unknown
    (TR-11)."""
    word = DISPOSITION_WORDS.get(rule.disposition)
    if word is None:
        return None
    return Action(
        disposition=word,
        preparation_steps=rule.preparation_steps,
        step_sources=tuple(
            StepCitation(s.step, source_ref(sources.get(s.source_document_id)))
            for s in rule.step_sources
        ),
    )
