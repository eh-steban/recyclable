"""Wire models for the `check_item` MCP tool (contract: item-answer.md v1).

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

# The longest item text the tool takes; INV-LLM-007, the value of /ask's
# query bound.
MAX_ITEM_LEN = 150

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


class ActionWire(_Wire):
    disposition: DispositionWord
    preparation_steps: list[str]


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


NoteWire = Annotated[
    NotConfirmedNote
    | StateRequiresCollectionNote
    | CityHelpNote
    | TiebreakFollowedNote
    | OptionsNote,
    Field(discriminator="code"),
]


class AnswerWire(_Wire):
    kind: Literal["answer"] = "answer"
    place: PlaceWire
    status: AnswerStatus
    deciding_layer: Layer | None
    layers: list[LayerWire]
    action: ActionWire | None
    notes: list[NoteWire]
    # Reserved for what changed since the person last asked (D4).
    changed: None = None


class RefusalWire(_Wire):
    kind: Literal["refusal"] = "refusal"
    reason: NoEvaluationReason


ItemAnswerWire = Annotated[
    AnswerWire | RefusalWire, Field(discriminator="kind")
]


class ItemTooLongWire(_Wire):
    """The tool's error for an item longer than MAX_ITEM_LEN (AC-09)."""

    error: Literal["item_too_long"] = "item_too_long"
    max_length: int = MAX_ITEM_LEN


class LookupFailedWire(_Wire):
    """The tool's error for an unexpected failure; its detail is only logged."""

    error: Literal["lookup_failed"] = "lookup_failed"
