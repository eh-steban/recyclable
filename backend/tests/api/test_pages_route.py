"""The page routes, on fake page services: no Postgres."""

from typing import final

from fastapi.testclient import TestClient

from src.api.deps import (
    get_jurisdiction_page_service,
    get_material_page_service,
)
from src.application.get_jurisdiction_page import JurisdictionPage, MaterialRow
from src.application.get_material_page import MaterialPage
from src.application.page_answer import QualifiedLinesOnly
from src.domain.knowledge_base.rule import AcceptedStatus
from src.main import create_app
from tests.utils.builders import make_jurisdiction, make_material, make_rule

app = create_app(admin_enabled=False)


@final
class _FakeGetJurisdictionPage:
    """Returns a pre-canned JurisdictionPage or None."""

    def __init__(self, result: JurisdictionPage | None) -> None:
        self._result = result

    def execute(self, _slug: str) -> JurisdictionPage | None:
        return self._result


@final
class _FakeGetMaterialPage:
    """Returns a pre-canned MaterialPage or None."""

    def __init__(self, result: MaterialPage | None) -> None:
        self._result = result

    def execute(
        self, _jurisdiction_slug: str, _material_slug: str
    ) -> MaterialPage | None:
        return self._result


_DENVER = make_jurisdiction(name="Denver", slug="denver-co-us")
_CANS = make_material(slug="aluminum-cans", canonical_name="Aluminum Cans")
_RULE = make_rule(
    jurisdiction_id=_DENVER.id,
    material_id=_CANS.id,
    accepted_status=AcceptedStatus.ACCEPTED,
)


def _jurisdiction_page() -> JurisdictionPage:
    return JurisdictionPage(
        jurisdiction=_DENVER,
        materials=(
            MaterialRow(
                material=_CANS,
                rule=_RULE,
                source=None,
                answer=QualifiedLinesOnly(),
            ),
        ),
    )


def _material_page() -> MaterialPage:
    return MaterialPage(
        jurisdiction=_DENVER,
        material=_CANS,
        rule=_RULE,
        source=None,
        answer=QualifiedLinesOnly(),
    )


def _client() -> TestClient:
    return TestClient(app, raise_server_exceptions=True)


def test_jurisdiction_page_happy_path() -> None:
    """GET /pages/jurisdiction/denver-co-us returns a JurisdictionPageWire."""
    fake_svc = _FakeGetJurisdictionPage(_jurisdiction_page())

    def _override() -> _FakeGetJurisdictionPage:
        return fake_svc

    app.dependency_overrides[get_jurisdiction_page_service] = _override
    try:
        resp = _client().get("/pages/jurisdiction/denver-co-us")
        assert resp.status_code == 200
        body = resp.json()
        assert body["jurisdiction"]["slug"] == "denver-co-us"
        assert isinstance(body["materials"], list)
    finally:
        app.dependency_overrides.pop(get_jurisdiction_page_service, None)


# ---------------------------------------------------------------------------
# GET /pages/jurisdiction/{slug} -- 404 on slug miss
# ---------------------------------------------------------------------------


def test_jurisdiction_page_slug_miss_returns_404() -> None:
    """GET /pages/jurisdiction/{unknown} returns HTTP 404 error='not_found'."""
    fake_svc = _FakeGetJurisdictionPage(None)

    def _override() -> _FakeGetJurisdictionPage:
        return fake_svc

    app.dependency_overrides[get_jurisdiction_page_service] = _override
    try:
        resp = _client().get("/pages/jurisdiction/does-not-exist")
        assert resp.status_code == 404
        assert resp.json()["error"] == "not_found"
    finally:
        app.dependency_overrides.pop(get_jurisdiction_page_service, None)


# ---------------------------------------------------------------------------
# GET /pages/jurisdiction/{slug}/material/{slug} -- happy path
# ---------------------------------------------------------------------------


def test_material_page_happy_path() -> None:
    """GET /pages/jurisdiction/{j}/material/{m} returns MaterialPageWire."""
    fake_svc = _FakeGetMaterialPage(_material_page())

    def _override() -> _FakeGetMaterialPage:
        return fake_svc

    app.dependency_overrides[get_material_page_service] = _override
    try:
        resp = _client().get(
            "/pages/jurisdiction/denver-co-us/material/aluminum-cans"
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["jurisdiction"]["slug"] == "denver-co-us"
        assert body["material"]["slug"] == "aluminum-cans"
        assert "rule" in body
    finally:
        app.dependency_overrides.pop(get_material_page_service, None)


# ---------------------------------------------------------------------------
# GET /pages/jurisdiction/{slug}/material/{slug} -- 404 on slug miss
# ---------------------------------------------------------------------------


def test_material_page_slug_miss_returns_404() -> None:
    """GET /pages/jurisdiction/{j}/material/{unknown} returns 404."""
    fake_svc = _FakeGetMaterialPage(None)

    def _override() -> _FakeGetMaterialPage:
        return fake_svc

    app.dependency_overrides[get_material_page_service] = _override
    try:
        resp = _client().get(
            "/pages/jurisdiction/denver-co-us/material/not-a-material"
        )
        assert resp.status_code == 404
        assert resp.json()["error"] == "not_found"
    finally:
        app.dependency_overrides.pop(get_material_page_service, None)
