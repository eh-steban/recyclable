"""The `check_item` MCP tool at /mcp (D57), through the SDK client."""

import dataclasses
import json
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from typing import cast

from fastapi import FastAPI
from pydantic import TypeAdapter

from src.api.schemas.item_answer import (
    MAX_ITEM_LEN,
    MAX_LOCATION_LEN,
    MAX_PROVIDER_LEN,
    ItemAnswerWire,
)
from src.application.answer_cache import AnswerCache
from src.application.look_up_item import LookUpItem
from src.domain.knowledge_base.jurisdiction import JurisdictionType
from src.domain.knowledge_base.material_normalizer import (
    MaterialNormalizerService,
)
from src.domain.knowledge_base.rule import AcceptedStatus
from src.domain.retrieval.evaluated_answer import (
    NoEvaluation,
    NoEvaluationReason,
)
from src.domain.retrieval.layered_answer import (
    Action,
    AnswerStatus,
    Candidate,
    Candidates,
    DateLabel,
    ItemLookup,
    Layer,
    LayeredAnswer,
    LayerReading,
    LayerStatement,
    MaterialRef,
    Note,
    NoteCode,
    PlaceCandidates,
    PlaceRef,
    Reading,
    SourceRef,
)
from src.domain.retrieval.us_places import UsPlaces
from src.main import create_app
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_material,
    make_rule,
)
from tests.utils.builders.places import make_place_directory
from tests.utils.fakes.catch_all_repo import MemCatchAllRepo
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo
from tests.utils.fakes.material_alias_search import MemMaterialAliasSearch
from tests.utils.fakes.material_repo import MemMaterialRepo
from tests.utils.fakes.rule_repo import MemRuleRepo
from tests.utils.fakes.source_repo import MemSourceRepo
from tests.utils.fakes.unserved_request_log import MemUnservedRequestLog
from tests.utils.mcp_client import answer_of, mcp_session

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


CAN = MaterialRef(name="aluminum can", slug="aluminum-can")
METAL = MaterialRef(name="Metal cans", slug="metal-cans")
CAN_ANSWER = LayeredAnswer(
    place=DENVER,
    status=AnswerStatus.ACCEPTED,
    deciding_layer=Layer.LOCAL,
    layers=(
        _statement(Layer.LOCAL, DENVER, "Aluminum cans"),
        _statement(Layer.STATE, COLORADO, "Metal cans"),
    ),
    action=Action(disposition="recycling", preparation_steps=("Rinse",)),
)
DENVER_CAN = ItemLookup(
    reading=Reading(
        item="aluminum can",
        layers=(
            LayerReading(Layer.LOCAL, CAN, None),
            LayerReading(Layer.STATE, METAL, "aluminum can"),
        ),
    ),
    outcome=CAN_ANSWER,
)


class _FailingLookUp:
    def execute(
        self, item: str, location: str, provider: str | None = None
    ) -> ItemLookup:
        raise RuntimeError("db.internal (10.0.0.5) SELECT secret FROM places")


class _RecordingLookUp:
    def __init__(self, result: ItemLookup) -> None:
        self.calls: list[tuple[str, str, str | None]] = []
        self._result: ItemLookup = result

    def execute(
        self, item: str, location: str, provider: str | None = None
    ) -> ItemLookup:
        self.calls.append((item, location, provider))
        return self._result


def _app(look_up: _RecordingLookUp | _FailingLookUp) -> FastAPI:
    @contextmanager
    def provide(
        _cache: AnswerCache,
    ) -> Generator[_RecordingLookUp | _FailingLookUp]:
        yield look_up

    return create_app(admin_enabled=False, look_up=provide)


async def test_tool_is_served_at_mcp() -> None:
    async with mcp_session(_app(_RecordingLookUp(DENVER_CAN))) as session:
        tools = await session.list_tools()

    (tool,) = [t for t in tools.tools if t.name == "check_item"]
    assert set(tool.inputSchema["required"]) == {"item", "location"}
    assert tool.annotations is not None
    assert tool.annotations.readOnlyHint is True
    # Only the calling app can show the notice to the person.
    assert "`notice`" in (tool.description or "")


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


async def test_over_length_location_is_rejected_before_lookup() -> None:
    look_up = _RecordingLookUp(DENVER_CAN)

    async with mcp_session(_app(look_up)) as session:
        result = await session.call_tool(
            "check_item",
            {"item": "can", "location": "x" * (MAX_LOCATION_LEN + 1)},
        )

    assert result.isError is True
    assert result.structuredContent == {
        "error": "location_too_long",
        "max_length": MAX_LOCATION_LEN,
    }
    assert look_up.calls == []


async def test_over_length_provider_is_rejected_before_lookup() -> None:
    look_up = _RecordingLookUp(DENVER_CAN)

    async with mcp_session(_app(look_up)) as session:
        result = await session.call_tool(
            "check_item",
            {
                "item": "can",
                "location": "Denver",
                "provider": "x" * (MAX_PROVIDER_LEN + 1),
            },
        )

    assert result.isError is True
    assert result.structuredContent == {
        "error": "provider_too_long",
        "max_length": MAX_PROVIDER_LEN,
    }
    assert look_up.calls == []


async def test_provider_reaches_the_lookup() -> None:
    look_up = _RecordingLookUp(DENVER_CAN)

    async with mcp_session(_app(look_up)) as session:
        result = await session.call_tool(
            "check_item",
            {"item": "can", "location": "Denver", "provider": "Acme Hauling"},
        )

    assert result.isError is False
    assert look_up.calls == [("can", "Denver", "Acme Hauling")]


async def test_denver_item_returns_layered_answer() -> None:
    look_up = _RecordingLookUp(DENVER_CAN)

    async with mcp_session(_app(look_up)) as session:
        result = await session.call_tool(
            "check_item", {"item": "aluminum can", "location": "Denver"}
        )

    assert look_up.calls == [("aluminum can", "Denver", None)]
    assert result.isError is False
    content = answer_of(result)
    assert content["kind"] == "answer"
    assert content["place"] == {"name": "Denver", "slug": "denver-co-us"}
    assert content["status"] == "accepted"
    assert content["deciding_layer"] == "local"
    layers = cast(list[dict[str, object]], content["layers"])
    assert [(s["layer"], s["quote"]) for s in layers] == [
        ("local", "Aluminum cans"),
        ("state", "Metal cans"),
    ]
    assert content["action"] == {
        "disposition": "recycling",
        "preparation_steps": ["Rinse"],
        "step_sources": [],
    }
    assert content["changed"] is None


async def test_refusal_carries_its_reason() -> None:
    refusal = ItemLookup(
        reading=Reading(item="moon rock"),
        outcome=NoEvaluation(reason=NoEvaluationReason.NO_EVIDENCE),
    )

    async with mcp_session(_app(_RecordingLookUp(refusal))) as session:
        result = await session.call_tool(
            "check_item", {"item": "moon rock", "location": "Denver"}
        )

    assert answer_of(result) == {
        "kind": "refusal",
        "reason": "no_evidence",
        "reading": {
            "item": "moon rock",
            "layers": [],
            "qualifiers": [],
            "unrecognized": [],
        },
    }


async def test_zip_spanning_places_lists_them() -> None:
    lookup = ItemLookup(
        reading=Reading(item="can"),
        outcome=PlaceCandidates(
            places=(PlaceRef(name="Aurora", slug="aurora-co-us"), DENVER)
        ),
    )

    content = await _content(lookup)

    assert content == {
        "kind": "place_candidates",
        "reason": "ambiguous_place",
        "reading": {
            "item": "can",
            "layers": [],
            "qualifiers": [],
            "unrecognized": [],
        },
        "places": [
            {"name": "Aurora", "slug": "aurora-co-us"},
            {"name": "Denver", "slug": "denver-co-us"},
        ],
    }


async def _content(lookup: ItemLookup) -> dict[str, object]:
    async with mcp_session(_app(_RecordingLookUp(lookup))) as session:
        result = await session.call_tool(
            "check_item", {"item": lookup.reading.item, "location": "Denver"}
        )
    assert result.isError is False
    answer = answer_of(result)
    assert answer
    _ = TypeAdapter(ItemAnswerWire).validate_python(answer)
    return answer


async def test_answer_candidates_and_not_found_carry_the_reading() -> None:
    greasy = Reading(
        item="greasy aluminum can lid",
        layers=(LayerReading(Layer.LOCAL, CAN, "aluminum can"),),
        qualifiers=("greasy",),
        unrecognized=("lid",),
    )
    answer = ItemLookup(
        reading=greasy,
        outcome=dataclasses.replace(
            CAN_ANSWER,
            notes=(Note(NoteCode.UNVERIFIED_WORD, word="lid"),),
        ),
    )
    candidates = ItemLookup(
        reading=Reading(item="can"),
        outcome=Candidates(
            place=DENVER,
            candidates=(
                Candidate(CAN, None, CAN_ANSWER),
                Candidate(
                    METAL,
                    "up to 5 gallons",
                    NoEvaluation(reason=NoEvaluationReason.NO_EVIDENCE),
                ),
            ),
        ),
    )
    not_found = ItemLookup(
        reading=Reading(item="tinfoyl", unrecognized=("tinfoyl",)),
        outcome=NoEvaluation(
            reason=NoEvaluationReason.UNCERTAIN_MATERIAL,
            closest=("aluminum foil",),
        ),
    )

    answered = await _content(answer)
    listed = await _content(candidates)
    missed = await _content(not_found)

    assert answered["kind"] == "answer"
    assert answered["reading"] == {
        "item": "greasy aluminum can lid",
        "layers": [
            {
                "layer": "local",
                "material": {"name": "aluminum can", "slug": "aluminum-can"},
                "alias": "aluminum can",
            }
        ],
        "qualifiers": ["greasy"],
        "unrecognized": ["lid"],
    }
    assert answered["notes"] == [{"code": "unverified_word", "word": "lid"}]
    assert listed["kind"] == "candidates"
    assert listed["reading"] == {
        "item": "can",
        "layers": [],
        "qualifiers": [],
        "unrecognized": [],
    }
    assert [
        (
            c["material"],
            c["qualifier"],
            cast(dict[str, object], c["answer"])["kind"],
        )
        for c in cast(list[dict[str, object]], listed["candidates"])
    ] == [
        ({"name": "aluminum can", "slug": "aluminum-can"}, None, "answer"),
        (
            {"name": "Metal cans", "slug": "metal-cans"},
            "up to 5 gallons",
            "refusal",
        ),
    ]
    assert missed == {
        "kind": "not_found",
        "reading": {
            "item": "tinfoyl",
            "layers": [],
            "qualifiers": [],
            "unrecognized": ["tinfoyl"],
        },
        "closest": ["aluminum foil"],
    }


async def test_basis_note_names_the_material() -> None:
    lookup = ItemLookup(
        reading=Reading(item="soiled gift box"),
        outcome=dataclasses.replace(
            CAN_ANSWER, notes=(Note(NoteCode.BASIS, material=CAN),)
        ),
    )

    content = await _content(lookup)

    assert content["notes"] == [
        {
            "code": "basis",
            "material": {"name": "aluminum can", "slug": "aluminum-can"},
        }
    ]


async def test_place_and_hauler_notes_are_codes() -> None:
    lookup = ItemLookup(
        reading=Reading(item="aluminum can"),
        outcome=dataclasses.replace(
            CAN_ANSWER,
            notes=(
                Note(NoteCode.LEFT_TO_CITY),
                Note(NoteCode.PROGRAM_MAY_DIFFER),
                Note(NoteCode.HAULER_MAY_DIFFER),
            ),
        ),
    )

    content = await _content(lookup)

    assert content["notes"] == [
        {"code": "left_to_city"},
        {"code": "program_may_differ"},
        {"code": "hauler_may_differ"},
    ]


async def test_response_validates_against_the_wire_model() -> None:
    async with mcp_session(_app(_RecordingLookUp(DENVER_CAN))) as session:
        result = await session.call_tool(
            "check_item", {"item": "aluminum can", "location": "Denver"}
        )

    wire = TypeAdapter(ItemAnswerWire).validate_python(answer_of(result))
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


class _Recorder:
    """Passes each repo call through, recording the method's name."""

    def __init__(self, inner: object, calls: list[str]) -> None:
        self._inner: object = inner
        self._calls: list[str] = calls

    def __getattr__(self, name: str) -> object:
        self._calls.append(name)
        return cast(object, getattr(self._inner, name))


def _recorded[T](inner: T, calls: list[str]) -> T:
    return cast(T, _Recorder(inner, calls))


async def test_two_calls_share_one_cache() -> None:
    places, rules = MemJurisdictionRepo(), MemRuleRepo()
    materials, sources = MemMaterialRepo(rules), MemSourceRepo()
    catch_alls, search = MemCatchAllRepo(), MemMaterialAliasSearch([])
    denver = make_jurisdiction(slug="denver-co-us", name="Denver")
    places.save(denver)
    places.save(
        make_jurisdiction(
            slug="colorado-us", name="Colorado", type=JurisdictionType.STATE
        )
    )
    can = make_material(slug="aluminum-can", canonical_name="aluminum can")
    materials.save(can)
    rules.save(make_rule(jurisdiction_id=denver.id, material_id=can.id))
    per_call: list[list[str]] = []

    @contextmanager
    def provide(cache: AnswerCache) -> Generator[LookUpItem]:
        calls: list[str] = []
        per_call.append(calls)
        yield LookUpItem(
            us_places=UsPlaces({}),
            jurisdiction_repo=_recorded(places, calls),
            rule_repo=_recorded(rules, calls),
            source_repo=_recorded(sources, calls),
            catch_all_repo=_recorded(catch_alls, calls),
            place_directory=make_place_directory(),
            material_normalizer=MaterialNormalizerService(
                alias_search=_recorded(search, calls),
                material_lookup=_recorded(materials, calls),
            ),
            today=lambda: date(2026, 12, 14),
            answer_cache=cache,
            unserved_log=MemUnservedRequestLog(),
            now=lambda: datetime(2026, 12, 14, 9, 30, tzinfo=UTC),
        )

    app = create_app(admin_enabled=False, look_up=provide)
    async with mcp_session(app) as session:
        first, second = [
            await session.call_tool(
                "check_item", {"item": "aluminum can", "location": "Denver"}
            )
            for _ in range(2)
        ]

    assert second.structuredContent == first.structuredContent
    assert len(per_call[0]) > 1
    assert per_call[1] == ["current_fingerprint"]
