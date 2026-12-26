"""AC-06: every layer either surface states is a current stored rule,
with its own quote, source, date and action."""

from collections.abc import Iterator

from pydantic import TypeAdapter

from src.api.schemas.item_answer import (
    AnswerBodyWire,
    ItemAnswerWire,
    LayerWire,
    LookupCandidatesWire,
)
from src.domain.retrieval.layered_answer import DISPOSITION_WORDS
from tests.utils.builders.lookup_world import (
    LookupWorld,
    make_stocked_lookup_world,
)
from tests.utils.surfaces import ask_mcp, ask_web, gold_requests

_WIRE: TypeAdapter[ItemAnswerWire] = TypeAdapter(ItemAnswerWire)


def _layers(content: object) -> Iterator[LayerWire]:
    """The layers of an answer and of each candidate's answer."""
    wire = _WIRE.validate_python(content)
    bodies = (
        [c.answer for c in wire.candidates]
        if isinstance(wire, LookupCandidatesWire)
        else [wire]
    )
    for body in bodies:
        if isinstance(body, AnswerBodyWire):
            yield from body.layers


def _assert_stored(world: LookupWorld, layer: LayerWire) -> None:
    assert layer.catch_all is False
    place = world.places.find_by_slug(layer.place.slug)
    assert place is not None
    (rule,) = [
        r
        for r in world.rules.find_for_jurisdiction(place.id)
        if r.source_quote == layer.quote
    ]
    source = world.sources.find_by_id(rule.source_document_id)
    material = world.materials.find_by_id(rule.material_id)
    assert source is not None and material is not None
    assert layer.place.name == place.name
    assert layer.material is not None
    assert (layer.material.name, layer.material.slug) == (
        material.canonical_name,
        material.slug,
    )
    assert layer.status == rule.accepted_status.value
    assert (layer.source.title, layer.source.url) == (source.title, source.url)
    assert layer.date == source.fetched_at.date()
    assert layer.action is not None
    assert layer.action.disposition == DISPOSITION_WORDS[rule.disposition]
    assert layer.action.preparation_steps == list(rule.preparation_steps)


async def test_every_quote_date_and_action_matches_a_stored_rule() -> None:
    world = make_stocked_lookup_world()
    requests = gold_requests()

    web = [r.json() for r in await ask_web(world.look_up, requests)]
    mcp = [content for _, content in await ask_mcp(world.look_up, requests)]

    layers = [layer for content in [*web, *mcp] for layer in _layers(content)]
    assert len(layers) > len(requests) // 4
    for layer in layers:
        _assert_stored(world, layer)
