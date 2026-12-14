"""Maps a `check_item` response to a SystemAnswer for the gold eval.

The response is validated against the wire models first. A `candidates`
or `place_candidates` response picks no answer, so it maps to None and
scores wrong (TR-06). `not_confirmed` is no gold status: it scores
wrong and counts as no answer, never as a refusal.
"""

from collections.abc import Mapping

from pydantic import TypeAdapter

from src.api.schemas.item_answer import (
    ActionWire,
    AnswerWire,
    ItemAnswerWire,
    NotFoundWire,
    ReadingWire,
    RefusalWire,
)
from src.domain.retrieval.location_resolver import (
    PlaceDirectory,
    resolve_location,
)
from tests.regression.gold_scoring import SystemAnswer, SystemLayer

_WIRE: TypeAdapter[ItemAnswerWire] = TypeAdapter(ItemAnswerWire)
_NEGATIONS = ("do not", "don't", "don’t", "never")


def is_negated(step: str) -> bool:
    return step.strip().lower().startswith(_NEGATIONS)


def _action_texts(action: ActionWire | None) -> tuple[str | None, str | None]:
    """The disposition word and the steps to do; the steps not to."""
    if action is None:
        return None, None
    do = [s for s in action.preparation_steps if not is_negated(s)]
    do_not = [s for s in action.preparation_steps if is_negated(s)]
    return " ".join([action.disposition, *do]), " ".join(do_not) or None


def _material(reading: ReadingWire, deciding_layer: str | None) -> str | None:
    """The deciding layer's material, else the first layer's."""
    layers = sorted(reading.layers, key=lambda r: r.layer != deciding_layer)
    return layers[0].material.name if layers else None


def _qualifier(reading: ReadingWire) -> str | None:
    return " ".join(reading.qualifiers) or None


def _place(answer: AnswerWire, location: str, directory: PlaceDirectory) -> str:
    """The asked location when the answer is for the place it names, so
    the scorer reads it as that place; else the answer's own place."""
    asked = {p.slug for p in resolve_location(location, directory)}
    return location if answer.place.slug in asked else answer.place.name


def map_check_item(
    content: Mapping[str, object],
    *,
    location: str,
    directory: PlaceDirectory,
) -> SystemAnswer | None:
    """Raises pydantic.ValidationError on a response off the contract."""
    wire = _WIRE.validate_python(content)
    if isinstance(wire, RefusalWire | NotFoundWire):
        return SystemAnswer(
            refused=True,
            accepted_status=None,
            deciding_layer=None,
            layers=(),
            action_text=None,
            material=_material(wire.reading, None),
            qualifier=_qualifier(wire.reading),
        )
    if not isinstance(wire, AnswerWire):
        return None
    deciding = (
        None if wire.deciding_layer is None else wire.deciding_layer.value
    )
    action_text, do_not_text = _action_texts(wire.action)
    return SystemAnswer(
        refused=False,
        accepted_status=wire.status.value,
        deciding_layer=deciding,
        layers=tuple(
            SystemLayer(
                layer=layer.layer.value,
                quote=layer.quote,
                source=layer.source.url,
                date_label=layer.date_label.value,
                date=layer.date,
            )
            for layer in wire.layers
        ),
        action_text=action_text,
        material=_material(wire.reading, deciding),
        qualifier=_qualifier(wire.reading),
        do_not_text=do_not_text,
        place=_place(wire, location, directory),
    )
