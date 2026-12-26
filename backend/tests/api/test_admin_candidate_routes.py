"""Admin candidate routes: a place's ranked candidates, and approval into a
registered source (AC-98, AC-100).

Shapes and errors per private/specs/contracts/ingestion-report.md, over
the real use case on in-memory repos. With the flag off neither route
exists.
"""

import uuid
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.deps import get_review_candidates
from src.application.register_source import RegisterSource
from src.application.review_candidates import ReviewCandidates
from src.domain.ingestion.discovery import (
    CandidateSorting,
    DomainClass,
    SourceCandidate,
    SourceCandidateId,
)
from src.domain.ingestion.registered_source import SourceLayer
from src.domain.knowledge_base.jurisdiction import (
    Jurisdiction,
    JurisdictionType,
)
from src.main import create_app
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_source_document,
)
from tests.utils.fakes.discovery import MemCandidateRepo
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo
from tests.utils.fakes.source_repo import MemSourceRepo

_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
_GOV = "https://www.denvergov.org/recycle"
_NEWS = "https://www.denverpost.com/recycling"
_PRIVATE = "https://intranet.example/recycling"
_BODY = {"region": "Colorado", "pages": None}


@dataclass
class _Admin:
    client: TestClient
    candidates: MemCandidateRepo
    ingestion: MemIngestionRepo
    sources: MemSourceRepo
    denver: Jurisdiction

    def listed(
        self, url: str, domain_class: DomainClass = DomainClass.GOV
    ) -> SourceCandidate:
        candidate = SourceCandidate.listed(
            id=SourceCandidateId(uuid.uuid4()),
            jurisdiction_id=self.denver.id,
            url=url,
            title="Recycling",
            sorting=CandidateSorting(
                official=domain_class is DomainClass.GOV,
                layer=SourceLayer.LOCAL,
                domain_class=domain_class,
            ),
            found_at=_AT,
        )
        self.candidates.save_candidate(candidate)
        return candidate

    def refused(self, url: str) -> SourceCandidate:
        candidate = SourceCandidate.refused(
            id=SourceCandidateId(uuid.uuid4()),
            jurisdiction_id=self.denver.id,
            url=url,
            title=None,
            refusal="refused: 10.0.0.5 is a private address",
            found_at=_AT,
        )
        self.candidates.save_candidate(candidate)
        return candidate


def _app_with_fakes(app: FastAPI) -> _Admin:
    jurisdictions = MemJurisdictionRepo()
    colorado = make_jurisdiction(
        name="Colorado", slug="colorado-us", type=JurisdictionType.STATE
    )
    denver = make_jurisdiction(parent_id=colorado.id)
    jurisdictions.save(colorado)
    jurisdictions.save(denver)
    candidates = MemCandidateRepo()
    ingestion = MemIngestionRepo()
    sources = MemSourceRepo()
    review = ReviewCandidates(
        jurisdiction_repo=jurisdictions,
        candidate_repo=candidates,
        register=RegisterSource(
            jurisdiction_repo=jurisdictions,
            ingestion_repo=ingestion,
            source_repo=sources,
        ),
    )
    app.dependency_overrides[get_review_candidates] = lambda: review
    return _Admin(
        TestClient(app, base_url="http://localhost"),
        candidates,
        ingestion,
        sources,
        denver,
    )


@pytest.fixture()
def admin() -> Generator[_Admin]:
    app = create_app(admin_enabled=True)
    yield _app_with_fakes(app)
    app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/admin/jurisdictions/denver-co-us/candidates"),
        ("POST", f"/admin/candidates/{uuid.uuid4()}/approve"),
    ],
)
def test_without_the_flag_no_candidate_route_exists(
    method: str, path: str
) -> None:
    app = create_app(admin_enabled=False)
    _ = _app_with_fakes(app)

    response = TestClient(app, base_url="http://localhost").request(
        method, path, json=_BODY
    )

    assert response.status_code == 404


def test_the_list_shows_each_candidate_ranked_with_its_sorting(
    admin: _Admin,
) -> None:
    refused = admin.refused(_PRIVATE)
    news = admin.listed(_NEWS, DomainClass.NEWS)
    gov = admin.listed(_GOV)

    response = admin.client.get("/admin/jurisdictions/denver-co-us/candidates")

    assert response.status_code == 200
    body = response.json()
    assert body["place"] == "City and County of Denver"
    assert [c["id"] for c in body["candidates"]] == [
        str(gov.id),
        str(news.id),
        str(refused.id),
    ]
    assert body["candidates"][0] == {
        "id": str(gov.id),
        "url": _GOV,
        "title": "Recycling",
        "state": "listed",
        "official": True,
        "layer": "local",
        "domain_class": "gov",
        "trust_weight": 3,
        "refusal": None,
        "found_at": "2026-12-13T09:00:00Z",
    }
    assert body["candidates"][2]["state"] == "refused"
    assert body["candidates"][2]["trust_weight"] is None
    assert "10.0.0.5" in body["candidates"][2]["refusal"]


def test_listing_an_unknown_place_is_not_found(admin: _Admin) -> None:
    response = admin.client.get("/admin/jurisdictions/nowhere/candidates")

    assert response.status_code == 404
    assert response.json()["error"] == "not_found"


def test_approving_registers_the_candidate_and_returns_the_list(
    admin: _Admin,
) -> None:
    gov = admin.listed(_GOV)

    response = admin.client.post(
        f"/admin/candidates/{gov.id}/approve",
        json={
            "region": "Colorado",
            "pages": "1-2",
            "drop_off": True,
            "in_columns": True,
        },
    )

    assert response.status_code == 200
    [candidate] = response.json()["candidates"]
    assert candidate["state"] == "approved"
    source = admin.ingestion.find_registered_source_by_url(_GOV)
    assert source is not None
    assert source.jurisdiction_id == admin.denver.id
    assert source.region == "Colorado"
    assert source.pages == "1-2"
    assert source.drop_off
    assert source.in_columns


def test_approving_an_unknown_candidate_is_not_found(admin: _Admin) -> None:
    response = admin.client.post(
        f"/admin/candidates/{uuid.uuid4()}/approve", json=_BODY
    )

    assert response.status_code == 404
    assert response.json()["error"] == "not_found"


def test_approving_a_refused_candidate_is_a_conflict(admin: _Admin) -> None:
    refused = admin.refused(_PRIVATE)

    response = admin.client.post(
        f"/admin/candidates/{refused.id}/approve", json=_BODY
    )

    assert response.status_code == 409
    assert response.json()["error"] == "candidate_not_listed"
    assert admin.ingestion.sources == {}


def test_an_address_another_place_holds_is_refused_registration(
    admin: _Admin,
) -> None:
    gov = admin.listed(_GOV)
    admin.sources.save(
        make_source_document(jurisdiction_id=admin.denver.parent_id, url=_GOV)
    )

    response = admin.client.post(
        f"/admin/candidates/{gov.id}/approve", json=_BODY
    )

    assert response.status_code == 409
    assert response.json()["error"] == "registration_refused"
    assert "detail" in response.json()


@pytest.mark.parametrize(
    "body",
    [{"region": "  ", "pages": None}, {"region": "Colorado", "pages": "9-2"}],
)
def test_a_blank_region_or_a_bad_range_is_invalid(
    admin: _Admin, body: dict[str, object]
) -> None:
    gov = admin.listed(_GOV)

    response = admin.client.post(
        f"/admin/candidates/{gov.id}/approve", json=body
    )

    assert response.status_code == 422
    assert response.json()["error"] == "invalid_registration"
    assert admin.ingestion.sources == {}
