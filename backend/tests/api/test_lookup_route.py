"""POST /lookup: the web ask page's lookup, the same as `check_item`."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from src.api.schemas.item_answer import (
    MAX_ITEM_LEN,
    MAX_LOCATION_LEN,
    MAX_PROVIDER_LEN,
)
from src.application.answer_cache import AnswerCache
from src.application.look_up_item import LookUpItem
from src.domain.ingestion.proposals import IngestionBatch, RunState
from src.domain.knowledge_base.rule import AcceptedStatus
from src.domain.retrieval.layered_answer import ItemLookup
from src.main import create_app
from tests.utils.builders.knowledge_base import make_rule
from tests.utils.builders.lookup_world import make_lookup_world
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.mcp_client import answer_of, mcp_session


class _NeverLookUp:
    def __init__(self) -> None:
        self.calls: int = 0

    def execute(
        self, item: str, location: str, provider: str | None = None
    ) -> ItemLookup:
        self.calls += 1
        raise AssertionError("the lookup ran")


class _FailingLookUp:
    def execute(
        self, item: str, location: str, provider: str | None = None
    ) -> ItemLookup:
        raise RuntimeError("db.internal (10.0.0.5) SELECT secret FROM places")


def _client(look_up: _NeverLookUp | _FailingLookUp) -> TestClient:
    @contextmanager
    def provide(
        _cache: AnswerCache,
    ) -> Generator[_NeverLookUp | _FailingLookUp]:
        yield look_up

    return TestClient(
        create_app(admin_enabled=False, look_up=provide),
        raise_server_exceptions=False,
    )


def test_over_length_item_is_rejected_before_lookup() -> None:
    look_up = _NeverLookUp()

    response = _client(look_up).post(
        "/lookup", json={"item": "x" * (MAX_ITEM_LEN + 1), "location": "Denver"}
    )

    assert response.status_code == 400
    assert response.json() == {"error": "item_too_long"}
    assert look_up.calls == 0


def test_max_length_item_is_looked_up() -> None:
    world = make_lookup_world()
    client = TestClient(create_app(admin_enabled=False, look_up=world.look_up))

    response = client.post(
        "/lookup", json={"item": "x" * MAX_ITEM_LEN, "location": "Denver"}
    )

    assert response.status_code == 200


def test_over_length_location_and_provider_are_rejected() -> None:
    look_up = _NeverLookUp()
    client = _client(look_up)

    location = client.post(
        "/lookup",
        json={"item": "can", "location": "x" * (MAX_LOCATION_LEN + 1)},
    )
    provider = client.post(
        "/lookup",
        json={
            "item": "can",
            "location": "Denver",
            "provider": "x" * (MAX_PROVIDER_LEN + 1),
        },
    )

    assert (location.status_code, location.json()) == (
        400,
        {"error": "location_too_long"},
    )
    assert (provider.status_code, provider.json()) == (
        400,
        {"error": "provider_too_long"},
    )
    assert look_up.calls == 0


def test_missing_location_is_a_validation_error() -> None:
    look_up = _NeverLookUp()

    response = _client(look_up).post("/lookup", json={"item": "can"})

    assert response.status_code == 422
    assert look_up.calls == 0


def test_failing_lookup_returns_only_a_fixed_error_code() -> None:
    response = _client(_FailingLookUp()).post(
        "/lookup", json={"item": "aluminum can", "location": "Denver"}
    )

    assert response.status_code == 500
    assert response.json() == {"error": "lookup_failed"}


def test_replaced_rule_never_appears() -> None:
    world = make_lookup_world()
    can = world.material("aluminum-can", "aluminum can")
    old = world.rule(
        world.denver_page, can, AcceptedStatus.REJECTED, "Cans: no"
    )
    world.rules.replace(
        old.id,
        make_rule(
            jurisdiction_id=world.denver.id,
            material_id=can.id,
            source_document_id=world.denver_page.id,
            source_quote="Aluminum cans",
        ),
    )
    client = TestClient(create_app(admin_enabled=False, look_up=world.look_up))

    response = client.post(
        "/lookup", json={"item": "aluminum can", "location": "Denver"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["kind"] == "answer"
    assert [layer["quote"] for layer in body["layers"]] == ["Aluminum cans"]


def test_answers_with_worker_down() -> None:
    world = make_lookup_world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.rule(
        world.denver_page, can, AcceptedStatus.ACCEPTED, "Aluminum cans"
    )
    ingestion = MemIngestionRepo()
    waiting = IngestionBatch.start_from_source(
        id=ingestion.next_batch_id(),
        registered_source_id=ingestion.next_registered_source_id(),
        model_id="claude-sonnet",
        prompt_version="extract_rules_v2",
        started_at=datetime(2026, 12, 14, tzinfo=UTC),
    ).wait()
    ingestion.save_batch(waiting)
    client = TestClient(create_app(admin_enabled=False, look_up=world.look_up))

    response = client.post(
        "/lookup", json={"item": "aluminum can", "location": "Denver"}
    )

    assert waiting.run_state is RunState.WAITING
    assert response.status_code == 200
    body = response.json()
    assert (body["kind"], body["status"]) == ("answer", "accepted")
    assert [layer["quote"] for layer in body["layers"]] == ["Aluminum cans"]


async def test_web_and_mcp_share_one_answer_cache() -> None:
    world = make_lookup_world()
    can = world.material("aluminum-can", "aluminum can")
    _ = world.rule(
        world.denver_page, can, AcceptedStatus.ACCEPTED, "Aluminum cans"
    )
    lookups: list[AnswerCache] = []

    @contextmanager
    def provide(cache: AnswerCache) -> Generator[LookUpItem]:
        lookups.append(cache)
        with world.look_up(cache) as use_case:
            yield use_case

    app = create_app(admin_enabled=False, look_up=provide)
    web = TestClient(app).post(
        "/lookup", json={"item": "aluminum can", "location": "Denver"}
    )
    async with mcp_session(app) as session:
        mcp = await session.call_tool(
            "check_item", {"item": "aluminum can", "location": "Denver"}
        )

    assert answer_of(mcp) == web.json()
    assert len(lookups) == 2
    assert lookups[0] is lookups[1] is app.state.answer_cache
