"""Admin rule-by-rule routes: approve one rule, list a place's live rules,
retire one, propose a correction (D22).

Shapes and errors per private/specs/contracts/ingestion-report.md, over
the real use cases on in-memory repos and a fake Jev. With the flag off
none of these routes exists (TR-12).
"""

import uuid
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from src.api.deps import (
    get_change_rule,
    get_db,
    get_jurisdiction_repo,
    get_material_repo,
    get_read_batches,
    get_review_batch,
    get_rule_repo,
    get_source_repo,
)
from src.application.change_rule import ChangeRule
from src.application.read_batches import ReadBatches
from src.application.review_batch import ReviewBatch
from src.config import settings
from src.domain.ingestion.proposals import (
    BatchProposals,
    IngestionBatch,
    IngestionBatchId,
    RuleProposal,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    RegisteredSourceId,
    SourceLayer,
)
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
    Disposition,
    Rule,
)
from src.main import create_app
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_material,
    make_rule,
    make_source_document,
)
from tests.utils.fakes.catch_all_repo import MemCatchAllRepo
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.jev_judge import FakeJevJudge
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo
from tests.utils.fakes.material_repo import MemMaterialRepo
from tests.utils.fakes.rule_repo import MemRuleRepo
from tests.utils.fakes.source_repo import MemSourceRepo

_PAGE = "https://www.denvergov.org/accepted"
_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
_TEXT = (
    "Aluminum cans go in the purple cart. Rinse the cans before you"
    + " recycle them. This cart also takes a carton and a glass bottle."
)
_CORRECTION = {
    "accepted_status": "accepted",
    "disposition": "curbside_recycle",
    "qualifier": None,
    "effective_from": None,
    "steps": ["Rinse the cans before you recycle them"],
    "stated_support": "Aluminum cans go in the purple cart",
}


@dataclass
class _Admin:
    client: TestClient
    ingestion: MemIngestionRepo
    rules: MemRuleRepo
    registered: RegisteredSource
    live: Rule
    judge: FakeJevJudge

    def store(self, *rules: RuleProposal) -> IngestionBatch:
        batch = IngestionBatch.start_from_source(
            id=IngestionBatchId(uuid.uuid4()),
            registered_source_id=self.registered.id,
            model_id="claude-opus-5-5",
            prompt_version="extract_rules_v2",
            started_at=_AT,
        ).finish(BatchProposals(rules=rules), _AT)
        self.ingestion.save_batch(batch)
        return batch


def _app_with_fakes(app: FastAPI, judge: FakeJevJudge) -> _Admin:
    denver = make_jurisdiction(name="City and County of Denver")
    jurisdictions = MemJurisdictionRepo()
    jurisdictions.save(denver)
    registered = RegisteredSource(
        id=RegisteredSourceId(uuid.uuid4()),
        url=_PAGE,
        jurisdiction_id=denver.id,
        layer=SourceLayer.LOCAL,
        region="Colorado",
    )
    ingestion = MemIngestionRepo()
    ingestion.save_registered_source(registered)
    sources = MemSourceRepo()
    document = make_source_document(
        jurisdiction_id=denver.id, url=_PAGE, source_text=_TEXT
    )
    sources.save(document)
    materials = MemMaterialRepo()
    aluminum = make_material(
        slug="aluminum-cans", canonical_name="aluminum can"
    )
    materials.save(aluminum)
    rules = MemRuleRepo()
    live = make_rule(
        jurisdiction_id=denver.id,
        material_id=aluminum.id,
        source_document_id=document.id,
        source_quote="Aluminum cans go in the purple cart.",
        disposition=Disposition.LANDFILL,
        extraction_id=uuid.uuid4(),
    )
    rules.save(live)
    review = ReviewBatch(
        ingestion_repo=ingestion,
        source_repo=sources,
        material_repo=materials,
        rule_repo=rules,
        catch_all_repo=MemCatchAllRepo(),
    )
    reader = ReadBatches(
        ingestion_repo=ingestion,
        jurisdiction_repo=jurisdictions,
        material_repo=materials,
    )
    change = ChangeRule(
        ingestion_repo=ingestion,
        jurisdiction_repo=jurisdictions,
        source_repo=sources,
        material_repo=materials,
        rule_repo=rules,
        judge=lambda: judge,
        clock=lambda: _AT,
    )
    app.dependency_overrides[get_review_batch] = lambda: review
    app.dependency_overrides[get_read_batches] = lambda: reader
    app.dependency_overrides[get_change_rule] = lambda: change
    app.dependency_overrides[get_jurisdiction_repo] = lambda: jurisdictions
    app.dependency_overrides[get_material_repo] = lambda: materials
    app.dependency_overrides[get_rule_repo] = lambda: rules
    app.dependency_overrides[get_source_repo] = lambda: sources
    return _Admin(
        TestClient(app, base_url="http://localhost"),
        ingestion,
        rules,
        registered,
        live,
        judge,
    )


def _admin(judge: FakeJevJudge | None = None) -> Generator[_Admin]:
    app = create_app(admin_enabled=True)
    yield _app_with_fakes(app, judge or FakeJevJudge())
    app.dependency_overrides.clear()


@pytest.fixture()
def admin() -> Generator[_Admin]:
    yield from _admin()


@pytest.fixture()
def admin_without_jev() -> Generator[_Admin]:
    yield from _admin(FakeJevJudge(down=lambda: True))


def _rule(material: str) -> RuleProposal:
    return RuleProposal(
        material=material,
        source_wording=material,
        stated_support=f"{material}s are taken",
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
        quote=material,
    )


# -- the flag (TR-12) ---------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        (
            "POST",
            f"/admin/batches/{uuid.uuid4()}/rules/{uuid.uuid4()}/approve",
        ),
        ("GET", "/admin/jurisdictions/denver-co-us/rules"),
        ("POST", f"/admin/rules/{uuid.uuid4()}/retire"),
        ("POST", f"/admin/rules/{uuid.uuid4()}/corrections"),
    ],
)
def test_without_the_flag_no_rule_route_exists(method: str, path: str) -> None:
    app = create_app(admin_enabled=False)
    _ = _app_with_fakes(app, FakeJevJudge())

    response = TestClient(app, base_url="http://localhost").request(
        method, path, json=_CORRECTION
    )

    assert response.status_code == 404


# -- one rule approved alone (AC-81) -----------------------------------------


def test_approving_one_rule_makes_it_current_and_keeps_the_batch(
    admin: _Admin,
) -> None:
    carton, glass = _rule("carton"), _rule("glass bottle")
    batch = admin.store(carton, glass)

    response = admin.client.post(
        f"/admin/batches/{batch.id}/rules/{carton.id}/approve"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "pending"
    assert [r["state"] for r in body["rules"]] == ["approved", "pending"]
    assert len(admin.rules.find_current()) == 2


def test_approving_a_batchs_last_rule_approves_the_batch(admin: _Admin) -> None:
    carton = _rule("carton")
    batch = admin.store(carton)

    response = admin.client.post(
        f"/admin/batches/{batch.id}/rules/{carton.id}/approve"
    )

    assert response.json()["state"] == "approved"


def test_approving_one_rule_twice_is_a_conflict(admin: _Admin) -> None:
    carton = _rule("carton")
    batch = admin.store(carton, _rule("glass bottle"))
    path = f"/admin/batches/{batch.id}/rules/{carton.id}/approve"
    _ = admin.client.post(path)

    response = admin.client.post(path)

    assert response.status_code == 409
    assert response.json()["error"] == "rule_not_pending"


def test_rejecting_a_rule_approved_alone_is_a_conflict(admin: _Admin) -> None:
    carton = _rule("carton")
    batch = admin.store(carton, _rule("glass bottle"))
    path = f"/admin/batches/{batch.id}/rules/{carton.id}"
    _ = admin.client.post(f"{path}/approve")

    response = admin.client.post(f"{path}/reject")

    assert response.status_code == 409
    assert response.json()["error"] == "rule_not_pending"


def test_approving_one_rule_on_a_current_key_is_a_conflict(
    admin: _Admin,
) -> None:
    aluminum = _rule("aluminum can")
    batch = admin.store(aluminum)

    response = admin.client.post(
        f"/admin/batches/{batch.id}/rules/{aluminum.id}/approve"
    )

    assert response.status_code == 409
    assert response.json()["error"] == "approval_conflict"


def test_approving_an_unknown_rule_is_not_found(admin: _Admin) -> None:
    batch = admin.store(_rule("carton"))

    response = admin.client.post(
        f"/admin/batches/{batch.id}/rules/{uuid.uuid4()}/approve"
    )

    assert response.status_code == 404
    assert response.json()["error"] == "not_found"


# -- live rules and retiring (AC-83, AC-84) -----------------------------------


def test_the_live_rules_of_a_place(admin: _Admin) -> None:
    response = admin.client.get("/admin/jurisdictions/denver-co-us/rules")

    assert response.status_code == 200
    body = response.json()
    assert body["place"] == "City and County of Denver"
    assert body["rules"] == [
        {
            "id": str(admin.live.id),
            "material": "aluminum can",
            "material_slug": "aluminum-cans",
            "qualifier": None,
            "accepted_status": "accepted",
            "disposition": "landfill",
            "quote": "Aluminum cans go in the purple cart.",
            "source_url": _PAGE,
            "steps": [],
            "effective_from": None,
            "confidence": "high",
            "extraction_id": str(admin.live.extraction_id),
        }
    ]


def test_the_live_rules_of_an_unknown_place_are_not_found(
    admin: _Admin,
) -> None:
    response = admin.client.get("/admin/jurisdictions/nowhere/rules")

    assert response.status_code == 404
    assert response.json()["error"] == "not_found"


def test_retiring_a_rule_takes_it_out_of_the_live_rules(admin: _Admin) -> None:
    response = admin.client.post(f"/admin/rules/{admin.live.id}/retire")

    assert response.status_code == 200
    assert response.json()["rules"] == []
    kept = admin.rules.find_by_id(admin.live.id)
    assert kept is not None
    assert kept.retired_at == _AT


def test_retiring_a_retired_rule_is_a_conflict(admin: _Admin) -> None:
    path = f"/admin/rules/{admin.live.id}/retire"
    _ = admin.client.post(path)

    response = admin.client.post(path)

    assert response.status_code == 409
    assert response.json()["error"] == "rule_not_current"


def test_retiring_an_unknown_rule_is_not_found(admin: _Admin) -> None:
    response = admin.client.post(f"/admin/rules/{uuid.uuid4()}/retire")

    assert response.status_code == 404
    assert response.json()["error"] == "not_found"


def test_live_rules_and_retiring_need_no_jev_key(
    admin: _Admin, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "typesafe_api_key", "")
    app = admin.client.app
    assert isinstance(app, FastAPI)
    del app.dependency_overrides[get_change_rule]
    app.dependency_overrides[get_db] = Session

    listed = admin.client.get("/admin/jurisdictions/denver-co-us/rules")
    retired = admin.client.post(f"/admin/rules/{admin.live.id}/retire")

    assert listed.status_code == 200
    assert retired.status_code == 200
    assert retired.json()["rules"] == []


# -- corrections (AC-85 to AC-89) --------------------------------------------


def test_a_correction_is_a_pending_batch_with_its_quote_and_jevs_read(
    admin: _Admin,
) -> None:
    response = admin.client.post(
        f"/admin/rules/{admin.live.id}/corrections", json=_CORRECTION
    )

    assert response.status_code == 201
    body = response.json()
    assert body["origin"] == "correction"
    assert body["state"] == "pending"
    assert body["source"]["url"] == _PAGE
    assert body["replaced_rule_ids"] == [str(admin.live.id)]
    [rule] = body["rules"]
    assert rule["quote"] == "Aluminum cans go in the purple cart."
    assert rule["jev_read"]["model"] == admin.judge.model
    assert rule["state"] == "pending"
    assert admin.rules.find_current() == [admin.live]


def test_an_approved_correction_replaces_the_live_rule(admin: _Admin) -> None:
    batch = admin.client.post(
        f"/admin/rules/{admin.live.id}/corrections", json=_CORRECTION
    ).json()
    [rule] = batch["rules"]

    response = admin.client.post(
        f"/admin/batches/{batch['id']}/rules/{rule['id']}/approve"
    )

    assert response.status_code == 200
    [current] = admin.rules.find_current()
    assert current.disposition is Disposition.CURBSIDE_RECYCLE
    old = admin.rules.find_by_id(admin.live.id)
    assert old is not None
    assert old.superseded_by == current.id


def test_a_correction_close_to_no_passage_is_unprocessable(
    admin: _Admin,
) -> None:
    response = admin.client.post(
        f"/admin/rules/{admin.live.id}/corrections",
        json=_CORRECTION | {"stated_support": "Batteries explode in trucks"},
    )

    assert response.status_code == 422
    assert response.json()["error"] == "not_anchored"
    assert admin.ingestion.find_batches() == []


def test_a_correction_jev_cannot_read_is_unavailable(
    admin_without_jev: _Admin,
) -> None:
    admin = admin_without_jev

    response = admin.client.post(
        f"/admin/rules/{admin.live.id}/corrections", json=_CORRECTION
    )

    assert response.status_code == 503
    assert response.json()["error"] == "jev_unavailable"
    assert admin.ingestion.find_batches() == []


def test_a_correction_of_a_retired_rule_is_a_conflict(admin: _Admin) -> None:
    _ = admin.client.post(f"/admin/rules/{admin.live.id}/retire")

    response = admin.client.post(
        f"/admin/rules/{admin.live.id}/corrections", json=_CORRECTION
    )

    assert response.status_code == 409
    assert response.json()["error"] == "rule_not_current"


def test_a_correction_with_an_unknown_disposition_is_invalid(
    admin: _Admin,
) -> None:
    response = admin.client.post(
        f"/admin/rules/{admin.live.id}/corrections",
        json=_CORRECTION | {"disposition": "the moon"},
    )

    assert response.status_code == 422
    assert admin.ingestion.find_batches() == []


def test_a_correction_with_no_stated_support_is_invalid(admin: _Admin) -> None:
    response = admin.client.post(
        f"/admin/rules/{admin.live.id}/corrections",
        json=_CORRECTION | {"stated_support": ""},
    )

    assert response.status_code == 422
    assert admin.ingestion.find_batches() == []
