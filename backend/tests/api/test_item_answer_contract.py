"""AC-07: both surfaces answer in item-answer.md's wire models, errors
included."""

from pydantic import TypeAdapter

from src.api.schemas.common import ErrorEnvelope
from src.api.schemas.item_answer import (
    MAX_ITEM_LEN,
    ItemAnswerWire,
    ItemTooLongWire,
)
from tests.utils.builders.lookup_world import make_stocked_lookup_world
from tests.utils.surfaces import ask_mcp, ask_web, gold_requests

_WIRE: TypeAdapter[ItemAnswerWire] = TypeAdapter(ItemAnswerWire)


async def test_every_answer_validates_on_both_surfaces() -> None:
    world = make_stocked_lookup_world()
    requests = gold_requests()

    web = await ask_web(world.look_up, requests)
    mcp = await ask_mcp(world.look_up, requests)

    for response in web:
        _ = _WIRE.validate_python(response.json())
    for _, content in mcp:
        _ = _WIRE.validate_python(content)


async def test_over_length_item_errors_validate_on_both_surfaces() -> None:
    world = make_stocked_lookup_world()
    request = {"item": "x" * (MAX_ITEM_LEN + 1), "location": "Denver"}

    (web,) = await ask_web(world.look_up, [request])
    ((is_error, content),) = await ask_mcp(world.look_up, [request])

    assert web.status_code == 400
    assert ErrorEnvelope.model_validate(web.json()).error == "item_too_long"
    assert is_error is True
    _ = ItemTooLongWire.model_validate(content)
