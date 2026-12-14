"""The `check_item` MCP tool at /mcp (D57), through the SDK client."""

import json
from collections.abc import Generator
from contextlib import contextmanager
from datetime import date

from fastapi import FastAPI
from pydantic import TypeAdapter

from src.api.schemas.item_answer import (
    MAX_ITEM_LEN,
    ItemAnswerWire,
)
from src.domain.knowledge_base.rule import AcceptedStatus
from src.domain.retrieval.evaluated_answer import (
    NoEvaluation,
    NoEvaluationReason,
)
from src.domain.retrieval.layered_answer import (
    Action,
    AnswerStatus,
    DateLabel,
    Layer,
    LayeredAnswer,
    LayerStatement,
    MaterialRef,
    PlaceRef,
    SourceRef,
)
from src.main import create_app
from tests.utils.mcp_client import mcp_session

DENVER = PlaceRef(name="Denver", slug="denver-co-us")
COLORADO = PlaceRef(name="Colorado", slug="colorado-us")


def _statement(layer: Layer, place: PlaceRef, quote: str) -> LayerStatement:
    return LayerStatement(
        layer=layer,
        place=place,
        material=MaterialRef(name="aluminum can", slug="aluminum-can"),
        status=AcceptedStatus.ACCEPTED,
        quote=quote,
        source=SourceRef(title="Guide", url=f"https://{place.slug}.gov"),
        date_label=DateLabel.VERIFIED_ON,
        date=date(2026, 11, 2),
        catch_all=False,
        action=Action(disposition="recycling"),
    )


DENVER_CAN = LayeredAnswer(
    place=DENVER,
    status=AnswerStatus.ACCEPTED,
    deciding_layer=Layer.LOCAL,
    layers=(
        _statement(Layer.LOCAL, DENVER, "Aluminum cans"),
        _statement(Layer.STATE, COLORADO, "Metal cans"),
    ),
    action=Action(disposition="recycling", preparation_steps=("Rinse",)),
)


class _FailingLookUp:
    def execute(self, item: str, location: str) -> LayeredAnswer | NoEvaluation:
        raise RuntimeError("db.internal (10.0.0.5) SELECT secret FROM places")


class _RecordingLookUp:
    def __init__(self, result: LayeredAnswer | NoEvaluation) -> None:
        self.calls: list[tuple[str, str]] = []
        self._result: LayeredAnswer | NoEvaluation = result

    def execute(self, item: str, location: str) -> LayeredAnswer | NoEvaluation:
        self.calls.append((item, location))
        return self._result


def _app(look_up: _RecordingLookUp | _FailingLookUp) -> FastAPI:
    @contextmanager
    def provide() -> Generator[_RecordingLookUp | _FailingLookUp]:
        yield look_up

    return create_app(admin_enabled=False, look_up=provide)


async def test_tool_is_served_at_mcp() -> None:
    async with mcp_session(_app(_RecordingLookUp(DENVER_CAN))) as session:
        tools = await session.list_tools()

    (tool,) = [t for t in tools.tools if t.name == "check_item"]
    assert set(tool.inputSchema["required"]) == {"item", "location"}
    assert tool.annotations is not None
    assert tool.annotations.readOnlyHint is True


async def test_over_length_item_is_rejected_before_lookup() -> None:
    look_up = _RecordingLookUp(DENVER_CAN)

    async with mcp_session(_app(look_up)) as session:
        result = await session.call_tool(
            "check_item",
            {"item": "x" * (MAX_ITEM_LEN + 1), "location": "Denver"},
        )

    assert result.isError is True
    assert result.structuredContent == {
        "error": "item_too_long",
        "max_length": MAX_ITEM_LEN,
    }
    assert look_up.calls == []


async def test_denver_item_returns_layered_answer() -> None:
    look_up = _RecordingLookUp(DENVER_CAN)

    async with mcp_session(_app(look_up)) as session:
        result = await session.call_tool(
            "check_item", {"item": "aluminum can", "location": "Denver"}
        )

    assert look_up.calls == [("aluminum can", "Denver")]
    assert result.isError is False
    content = result.structuredContent
    assert content is not None
    assert content["kind"] == "answer"
    assert content["status"] == "accepted"
    assert content["deciding_layer"] == "local"
    assert [(s["layer"], s["quote"]) for s in content["layers"]] == [
        ("local", "Aluminum cans"),
        ("state", "Metal cans"),
    ]
    assert content["action"] == {
        "disposition": "recycling",
        "preparation_steps": ["Rinse"],
    }
    assert content["changed"] is None


async def test_refusal_carries_its_reason() -> None:
    refusal = NoEvaluation(reason=NoEvaluationReason.NO_EVIDENCE)

    async with mcp_session(_app(_RecordingLookUp(refusal))) as session:
        result = await session.call_tool(
            "check_item", {"item": "moon rock", "location": "Denver"}
        )

    assert result.structuredContent == {
        "kind": "refusal",
        "reason": "no_evidence",
    }


async def test_response_validates_against_the_wire_model() -> None:
    async with mcp_session(_app(_RecordingLookUp(DENVER_CAN))) as session:
        result = await session.call_tool(
            "check_item", {"item": "aluminum can", "location": "Denver"}
        )

    wire = TypeAdapter(ItemAnswerWire).validate_python(result.structuredContent)
    assert wire.kind == "answer"


async def test_failing_lookup_returns_only_a_fixed_error_code() -> None:
    async with mcp_session(_app(_FailingLookUp())) as session:
        result = await session.call_tool(
            "check_item", {"item": "aluminum can", "location": "Denver"}
        )

    assert result.isError is True
    assert result.structuredContent == {"error": "lookup_failed"}
    (text,) = result.content
    assert text.type == "text"
    assert json.loads(text.text) == {"error": "lookup_failed"}
