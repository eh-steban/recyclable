"""Wire models for the `check_item` MCP tool and POST /lookup (contract:
item-answer.md v1).

The server writes no prose: statuses, labels and notes are codes, and
every quote and URL is copied from stored data.
"""

import datetime
from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from src.domain.retrieval.evaluated_answer import NoEvaluationReason
from src.domain.retrieval.layered_answer import (
    AnswerStatus,
    DateLabel,
    DispositionWord,
    Layer,
)

# The longest item text either surface takes (INV-LLM-007).
MAX_ITEM_LEN = 150
MAX_LOCATION_LEN = 100
MAX_PROVIDER_LEN = 100

StatusWord = Literal["accepted", "rejected", "conditional"]


class _Wire(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class PlaceWire(_Wire):
    name: str
    slug: str


class MaterialWire(_Wire):
    name: str
    slug: str


class SourceWire(_Wire):
    title: str
    url: str


class StepSourceWire(_Wire):
    step: str
    source: SourceWire


class ActionWire(_Wire):
    disposition: DispositionWord
    preparation_steps: list[str]
    # Only the steps quoted from another page than the rule's own source.
    step_sources: list[StepSourceWire]


class LayerWire(_Wire):
    layer: Layer
    place: PlaceWire
    # None on a catch-all statement.
    material: MaterialWire | None
    # None only on a catch-all statement that does not decide.
    status: StatusWord | None
    quote: str
    source: SourceWire
    date_label: DateLabel
    date: datetime.date
    catch_all: bool
    action: ActionWire | None


class NotConfirmedNote(_Wire):
    code: Literal["not_confirmed"] = "not_confirmed"


class StateRequiresCollectionNote(_Wire):
    code: Literal["state_requires_collection"] = "state_requires_collection"
    by: datetime.date


class CityHelpNote(_Wire):
    code: Literal["city_help"] = "city_help"
    url: str


class TiebreakFollowedNote(_Wire):
    code: Literal["tiebreak_followed"] = "tiebreak_followed"
    rule: Literal["safer_step"] = "safer_step"
    layer: Layer


class OptionsNote(_Wire):
    code: Literal["options"] = "options"
    layer: Layer


class UnverifiedWordNote(_Wire):
    code: Literal["unverified_word"] = "unverified_word"
    word: str


class BasisNote(_Wire):
    code: Literal["basis"] = "basis"
    material: MaterialWire


class ProgramMayDifferNote(_Wire):
    code: Literal["program_may_differ"] = "program_may_differ"


class LeftToCityNote(_Wire):
    code: Literal["left_to_city"] = "left_to_city"


class HaulerMayDifferNote(_Wire):
    code: Literal["hauler_may_differ"] = "hauler_may_differ"


NoteWire = Annotated[
    NotConfirmedNote
    | StateRequiresCollectionNote
    | CityHelpNote
    | TiebreakFollowedNote
    | OptionsNote
    | UnverifiedWordNote
    | BasisNote
    | ProgramMayDifferNote
    | LeftToCityNote
    | HaulerMayDifferNote,
    Field(discriminator="code"),
]


class LayerReadingWire(_Wire):
    layer: Layer
    material: MaterialWire
    # None when the layer matched the material's own name or by similarity.
    alias: str | None


class ReadingWire(_Wire):
    item: str
    layers: list[LayerReadingWire]
    qualifiers: list[str]
    unrecognized: list[str]


class AnswerBodyWire(_Wire):
    """An answer, without its reading: a candidate's own answer."""

    kind: Literal["answer"] = "answer"
    place: PlaceWire
    status: AnswerStatus
    deciding_layer: Layer | None
    layers: list[LayerWire]
    action: ActionWire | None
    notes: list[NoteWire]
    # Reserved for what changed since the person last asked (D4).
    changed: None = None


class RefusalBodyWire(_Wire):
    """A refusal, without its reading: a candidate's own refusal."""

    kind: Literal["refusal"] = "refusal"
    reason: NoEvaluationReason


class AnswerWire(AnswerBodyWire):
    reading: ReadingWire


class RefusalWire(RefusalBodyWire):
    reading: ReadingWire


class LookupCandidateWire(_Wire):
    material: MaterialWire
    # Set only on a candidate that is one qualified rule's line (TR-16).
    qualifier: str | None
    answer: Annotated[
        AnswerBodyWire | RefusalBodyWire, Field(discriminator="kind")
    ]


class LookupCandidatesWire(_Wire):
    kind: Literal["candidates"] = "candidates"
    place: PlaceWire
    reading: ReadingWire
    candidates: list[LookupCandidateWire]


class PlaceCandidatesWire(_Wire):
    """A ZIP spanning several places: none is chosen (AC-35, D22)."""

    kind: Literal["place_candidates"] = "place_candidates"
    reason: Literal["ambiguous_place"] = "ambiguous_place"
    reading: ReadingWire
    places: list[PlaceWire]


class NotFoundWire(_Wire):
    kind: Literal["not_found"] = "not_found"
    reading: ReadingWire
    # The closest known materials' names, most similar first (AC-31).
    closest: list[str]


ItemAnswerWire = Annotated[
    AnswerWire
    | LookupCandidatesWire
    | PlaceCandidatesWire
    | NotFoundWire
    | RefusalWire,
    Field(discriminator="kind"),
]


class ItemTooLongWire(_Wire):
    """The tool's error for an item longer than MAX_ITEM_LEN (AC-09)."""

    error: Literal["item_too_long"] = "item_too_long"
    max_length: int = MAX_ITEM_LEN


class LocationTooLongWire(_Wire):
    """The tool's error for a location longer than MAX_LOCATION_LEN."""

    error: Literal["location_too_long"] = "location_too_long"
    max_length: int = MAX_LOCATION_LEN


class ProviderTooLongWire(_Wire):
    """The tool's error for a provider longer than MAX_PROVIDER_LEN."""

    error: Literal["provider_too_long"] = "provider_too_long"
    max_length: int = MAX_PROVIDER_LEN


class RateLimitedWire(_Wire):
    """The tool's error for a call past the rate limit (AC-39)."""

    error: Literal["rate_limited"] = "rate_limited"
    limit: int
    window_seconds: int


class LookupFailedWire(_Wire):
    """The tool's error for an unexpected failure; its detail is only logged."""

    error: Literal["lookup_failed"] = "lookup_failed"


class LookupRequest(BaseModel):
    """POST /lookup's body: `check_item`'s arguments. The bounds are
    checked by the route, so an over-length value is a 400, not a 422."""

    item: str
    location: str
    provider: str | None = None
