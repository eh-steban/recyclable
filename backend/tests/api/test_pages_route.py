"""The page routes, on fake page services: no Postgres."""

import uuid
from typing import final

from fastapi.testclient import TestClient

from src.api.deps import (
    get_jurisdiction_page_service,
    get_material_page_service,
)
from src.api.schemas.common import CitationWire
from src.api.schemas.jurisdiction_page import (
    JurisdictionPageWire,
    JurisdictionWire,
    MaterialDetailWire,
    MaterialPageWire,
    MaterialSummaryWire,
    RuleWire,
)
from src.domain.retrieval.layered_answer import AnswerStatus, Layer
from src.main import create_app

app = create_app(admin_enabled=False)


@final
class _FakeGetJurisdictionPage:
    """Returns a pre-canned JurisdictionPageWire or None."""

    def __init__(self, result: JurisdictionPageWire | None) -> None:
        self._result = result
        self.call_count = 0

    def execute(self, _slug: str) -> JurisdictionPageWire | None:
        self.call_count += 1
        return self._result


@final
class _FakeGetMaterialPage:
    """Returns a pre-canned MaterialPageWire or None."""

    def __init__(self, result: MaterialPageWire | None) -> None:
        self._result = result
        self.call_count = 0

    def execute(
        self, _jurisdiction_slug: str, _material_slug: str
    ) -> MaterialPageWire | None:
        self.call_count += 1
        return self._result


def _jurisdiction_page() -> JurisdictionPageWire:
    return JurisdictionPageWire(
        jurisdiction=JurisdictionWire(
            id=str(uuid.uuid4()),
            name="Denver",
            slug="denver-co-us",
        ),
        materials=[
            MaterialSummaryWire(
                id=str(uuid.uuid4()),
                slug="aluminum-cans",
                canonical_name="Aluminum Cans",
                accepted_status="accepted",
                needs_preparation=False,
                citation=CitationWire(
                    title="Denver Recycling Guide",
                    url="https://denvergov.org/recycling",
                    quote=None,
                ),
                status=AnswerStatus.ACCEPTED,
                deciding_layer=Layer.LOCAL,
            )
        ],
    )


def _material_page() -> MaterialPageWire:
    return MaterialPageWire(
        jurisdiction=JurisdictionWire(
            id=str(uuid.uuid4()),
            name="Denver",
            slug="denver-co-us",
        ),
        material=MaterialDetailWire(
            id=str(uuid.uuid4()),
            slug="aluminum-cans",
            canonical_name="Aluminum Cans",
        ),
        rule=RuleWire(
            disposition="curbside_recycle",
            accepted_status="accepted",
            preparation_steps=[],
            exceptions=[],
            warnings=[],
        ),
        citations=[
            CitationWire(
                title="Denver Recycling Guide",
                url="https://denvergov.org/recycling",
                quote=None,
            )
        ],
        status="unknown",
        deciding_layer=None,
        layers=[],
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
