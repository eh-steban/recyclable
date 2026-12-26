"""Admin batch-review routes, with the ADMIN_ENABLED flag on and off.

With the flag off no `/admin` route exists (TR-12, INV-AUTH-003,
INV-AUTH-001, AC-71). With it on, the routes serve the shapes in
private/specs/contracts/ingestion-report.md over the real use cases on
in-memory repos: failed rules first, dropped rules apart, and each
refusal as its contract error.
"""

import dataclasses
import uuid
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import override

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

import src.infra.db.session as db_session_module
from src.api.deps import get_read_batches, get_review_batch
from src.application.propose_owner_alias import ProposeOwnerAlias
from src.application.read_batches import ReadBatches
from src.application.review_batch import ReviewBatch
from src.domain.exceptions import DuplicateAggregateError
from src.domain.ingestion.jev import JevAnswer, JevRead
from src.domain.ingestion.proposals import (
    AliasProposal,
    AliasProposalState,
    BatchProposals,
    BatchState,
    CatchAllProposal,
    IngestionBatch,
    IngestionBatchId,
    ParentMaterialProposal,
    RuleProposal,
    RuleProposalState,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    RegisteredSourceId,
    SourceLayer,
)
from src.domain.knowledge_base.material import MaterialAlias
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition, Rule
from src.main import create_app
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_material,
    make_source_document,
)
from tests.utils.fakes.catch_all_repo import MemCatchAllRepo
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.jurisdiction_repo import MemJurisdictionRepo
from tests.utils.fakes.material_repo import MemMaterialRepo
from tests.utils.fakes.rule_repo import MemRuleRepo
from tests.utils.fakes.source_repo import MemSourceRepo

_PAGE = "https://www.denvergov.org/accepted"
_TEXT = "Taken: bucket, carton, invented, jar, paint."
_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
_READ = JevRead(
    model="jev-1.13.0",
    answers={"same_meaning": JevAnswer("yes", 0.93, {"yes": 0.93})},
)


def _rule(
    material: str, state: RuleProposalState = RuleProposalState.PENDING
) -> RuleProposal:
    return RuleProposal(
        material=material,
        source_wording=material,
        stated_support=f"{material}s are taken",
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
        quote=None if state is RuleProposalState.DROPPED else material,
        state=state,
        jev_read=None if state is RuleProposalState.DROPPED else _READ,
    )


@dataclass
class _Admin:
    client: TestClient
    ingestion: MemIngestionRepo
    rules: MemRuleRepo
    materials: MemMaterialRepo
    registered: RegisteredSource

    def marks(self) -> dict[str, bool]:
        return {
            a.alias: a.analogy
            for m in self.materials.all_materials()
            for a in self.materials.find_aliases_for(m.id)
        }

    def store(
        self, proposals: BatchProposals, started_at: datetime = _AT
    ) -> IngestionBatch:
        batch = IngestionBatch.start_from_source(
            id=IngestionBatchId(uuid.uuid4()),
            registered_source_id=self.registered.id,
            model_id="claude-opus-5-5",
            prompt_version="extract_rules_v2",
            started_at=started_at,
        ).finish(proposals, started_at)
        self.ingestion.save_batch(batch)
        return batch


def _app_with_fakes(app: FastAPI) -> _Admin:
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
    sources.save(
        make_source_document(
            jurisdiction_id=denver.id, url=_PAGE, source_text=_TEXT
        )
    )
    rules = MemRuleRepo()
    materials = MemMaterialRepo()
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
    app.dependency_overrides[get_review_batch] = lambda: review
    app.dependency_overrides[get_read_batches] = lambda: reader
    return _Admin(
        TestClient(app, base_url="http://localhost"),
        ingestion,
        rules,
        materials,
        registered,
    )


@pytest.fixture()
def admin() -> Generator[_Admin]:
    app = create_app(admin_enabled=True)
    yield _app_with_fakes(app)
    app.dependency_overrides.clear()


# -- the flag (TR-12, AC-71) --------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/admin/batches"),
        ("GET", f"/admin/batches/{uuid.uuid4()}"),
        ("POST", f"/admin/batches/{uuid.uuid4()}/approve"),
        (
            "POST",
            f"/admin/batches/{uuid.uuid4()}/rules/{uuid.uuid4()}/reject",
        ),
        (
            "POST",
            f"/admin/batches/{uuid.uuid4()}/aliases/{uuid.uuid4()}/approve",
        ),
    ],
)
def test_without_the_flag_no_admin_route_exists(method: str, path: str) -> None:
    app = create_app(admin_enabled=False)
    _ = _app_with_fakes(app)

    response = TestClient(app, base_url="http://localhost").request(
        method, path
    )

    assert response.status_code == 404


def test_without_the_flag_the_openapi_spec_has_no_admin_path() -> None:
    spec = TestClient(create_app(admin_enabled=False)).get("/openapi.json")

    assert not [p for p in spec.json()["paths"] if p.startswith("/admin")]


# -- reading (AC-54 to AC-56, AC-61, AC-72, AC-73, AC-78) ---------------------


def test_the_list_names_each_batch_with_its_source_and_counts(
    admin: _Admin,
) -> None:
    batch = admin.store(
        BatchProposals(
            rules=(_rule("carton"), _rule("jar", RuleProposalState.FAILED)),
            dropped=(_rule("invented", RuleProposalState.DROPPED),),
        )
    )

    response = admin.client.get("/admin/batches")

    assert response.status_code == 200
    [summary] = response.json()["batches"]
    assert summary["id"] == str(batch.id)
    assert summary["origin"] == "source"
    assert summary["source"] == {
        "url": _PAGE,
        "place": "City and County of Denver",
    }
    assert summary["state"] == "pending"
    assert summary["counts"] == {
        "rules": 2,
        "failed": 1,
        "dropped": 1,
        "aliases": 0,
        "parents": 0,
        "catch_alls": 0,
    }


def test_the_list_names_the_one_alias_a_demand_batch_proposes(
    admin: _Admin,
) -> None:
    admin.materials.save(make_material(slug="jar", canonical_name="glass jar"))
    _ = admin.store(BatchProposals(aliases=(AliasProposal("a", "b", "c"),)))
    owned = ProposeOwnerAlias(
        material_repo=admin.materials,
        ingestion_repo=admin.ingestion,
        clock=lambda: datetime(2026, 12, 23, tzinfo=UTC),
    ).execute("jar", "jam jar", "a glass jar")

    batches = admin.client.get("/admin/batches").json()["batches"]

    named = {b["id"]: b["proposed_name"] for b in batches}
    assert named.pop(str(owned.id)) == {
        "id": str(owned.aliases[0].id),
        "alias": "jam jar",
        "material": "glass jar",
        "reason": "a glass jar",
        "state": "pending",
    }
    assert list(named.values()) == [None]


def test_a_batch_lists_failed_rules_first_and_dropped_apart(
    admin: _Admin,
) -> None:
    batch = admin.store(
        BatchProposals(
            rules=(_rule("carton"), _rule("jar", RuleProposalState.FAILED)),
            dropped=(_rule("invented", RuleProposalState.DROPPED),),
        )
    )

    body = admin.client.get(f"/admin/batches/{batch.id}").json()

    assert [r["material"] for r in body["rules"]] == ["jar", "carton"]
    assert [r["material"] for r in body["dropped"]] == ["invented"]
    carton = body["rules"][1]
    assert carton["quote"] == "carton"
    assert carton["source_url"] == _PAGE
    assert carton["jev_read"] == {
        "model": "jev-1.13.0",
        "answers": [
            {"question": "same_meaning", "choice": "yes", "probability": 0.93}
        ],
    }


def test_a_batch_shows_each_rule_qualifier(admin: _Admin) -> None:
    small = dataclasses.replace(_rule("bucket"), qualifier="up to 5 gallons")
    batch = admin.store(BatchProposals(rules=(small, _rule("carton"))))

    body = admin.client.get(f"/admin/batches/{batch.id}").json()

    assert [(r["material"], r["qualifier"]) for r in body["rules"]] == [
        ("bucket", "up to 5 gallons"),
        ("carton", None),
    ]


def test_a_batch_marks_what_changed_since_the_previous_run(
    admin: _Admin,
) -> None:
    first = admin.store(BatchProposals(rules=(_rule("carton"), _rule("jar"))))
    refused = dataclasses.replace(
        _rule("carton"), accepted_status=AcceptedStatus.REJECTED
    )
    second = admin.store(
        BatchProposals(rules=(refused, _rule("bucket"))),
        started_at=_AT + timedelta(days=1),
    )

    body = admin.client.get(f"/admin/batches/{second.id}").json()

    carton, bucket = body["rules"]
    assert carton["change"]["differences"] == ["answer"]
    assert carton["change"]["previous"]["accepted_status"] == "accepted"
    assert bucket["change"] == {"previous": None, "differences": []}
    assert body["compared_with"]["id"] == str(first.id)
    assert [r["material"] for r in body["compared_with"]["gone"]] == ["jar"]


def test_an_alias_stored_as_an_analogy_is_marked_to_read(
    admin: _Admin,
) -> None:
    alias = AliasProposal("carton", "milk box", "said so")
    _ = admin.store(BatchProposals(rules=(_rule("carton"),), aliases=(alias,)))
    material = make_material(canonical_name="carton", slug="carton")
    admin.materials.save(material)
    admin.materials.save_alias(
        MaterialAlias(material_id=material.id, alias="milk box", analogy=True)
    )
    again = dataclasses.replace(alias, id=uuid.uuid4())
    second = admin.store(
        BatchProposals(rules=(_rule("carton"),), aliases=(again,)),
        started_at=_AT + timedelta(days=1),
    )

    body = admin.client.get(f"/admin/batches/{second.id}").json()

    assert [a["changed"] for a in body["aliases"]] == [True]


def test_an_unfinished_run_is_not_compared(admin: _Admin) -> None:
    _ = admin.store(BatchProposals(rules=(_rule("carton"),)))
    running = IngestionBatch.start_from_source(
        id=IngestionBatchId(uuid.uuid4()),
        registered_source_id=admin.registered.id,
        model_id="claude-opus-5-5",
        prompt_version="extract_rules_v2",
        started_at=_AT + timedelta(days=1),
    )
    admin.ingestion.save_batch(running)

    body = admin.client.get(f"/admin/batches/{running.id}").json()

    assert body["compared_with"] is None


def test_a_first_run_has_nothing_to_compare_with(admin: _Admin) -> None:
    batch = admin.store(BatchProposals(rules=(_rule("carton"),)))

    body = admin.client.get(f"/admin/batches/{batch.id}").json()

    assert body["compared_with"] is None
    assert body["rules"][0]["change"] is None


def test_a_batch_shows_aliases_parents_and_the_catch_all(
    admin: _Admin,
) -> None:
    soup = AliasProposal(
        "metal can",
        "soup can",
        "soup cans are steel or aluminum",
        AliasProposalState.JEV_REJECTED,
        jev_read=_READ,
    )
    batch = admin.store(
        BatchProposals(
            aliases=(soup,),
            parents=(
                ParentMaterialProposal(
                    "metal can", ("aluminum can", "steel can")
                ),
            ),
            catch_alls=(
                CatchAllProposal("unlisted", quote="If it is not listed"),
            ),
        )
    )

    body = admin.client.get(f"/admin/batches/{batch.id}").json()

    [alias] = body["aliases"]
    assert alias["state"] == "jev_rejected"
    assert alias["material"] == "metal can"
    assert alias["reason"] == "soup cans are steel or aluminum"
    assert alias["jev_read"]["model"] == "jev-1.13.0"
    [parent] = body["parents"]
    assert parent["children"] == ["aluminum can", "steel can"]
    [catch_all] = body["catch_alls"]
    assert catch_all["quote"] == "If it is not listed"
    assert catch_all["source_url"] == _PAGE


def test_an_unknown_batch_is_not_found(admin: _Admin) -> None:
    response = admin.client.get(f"/admin/batches/{uuid.uuid4()}")

    assert response.status_code == 404
    assert response.json()["error"] == "not_found"


def test_a_batch_id_that_is_not_a_uuid_is_invalid(admin: _Admin) -> None:
    response = admin.client.get("/admin/batches/not-a-uuid")

    assert response.status_code == 422


# -- review steps -------------------------------------------------------------


def test_approving_a_batch_makes_its_rules_current(admin: _Admin) -> None:
    batch = admin.store(BatchProposals(rules=(_rule("carton"),)))

    response = admin.client.post(f"/admin/batches/{batch.id}/approve")

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "approved"
    assert [r["state"] for r in body["rules"]] == ["approved"]
    assert (
        len(admin.rules.find_for_jurisdiction(admin.registered.jurisdiction_id))
        == 1
    )


def test_approving_twice_is_a_conflict(admin: _Admin) -> None:
    batch = admin.store(BatchProposals(rules=(_rule("carton"),)))
    _ = admin.client.post(f"/admin/batches/{batch.id}/approve")

    response = admin.client.post(f"/admin/batches/{batch.id}/approve")

    assert response.status_code == 409
    assert response.json()["error"] == "batch_wrong_state"


def test_an_approval_that_loses_a_race_is_a_conflict(
    admin: _Admin, monkeypatch: pytest.MonkeyPatch
) -> None:
    batch = admin.store(BatchProposals(rules=(_rule("carton"),)))

    def taken(_rule: Rule) -> None:
        raise DuplicateAggregateError("rule", "carton")

    monkeypatch.setattr(admin.rules, "add", taken)

    response = admin.client.post(f"/admin/batches/{batch.id}/approve")

    assert response.status_code == 409
    assert response.json()["error"] == "approval_conflict"
    stored = admin.ingestion.find_batch(batch.id)
    assert stored is not None
    assert stored.state is BatchState.PENDING


def test_an_approval_leaving_two_current_rules_is_refused(
    admin: _Admin,
) -> None:
    batch = admin.store(BatchProposals(rules=(_rule("paint"), _rule("paint"))))

    response = admin.client.post(f"/admin/batches/{batch.id}/approve")

    assert response.status_code == 409
    body = response.json()
    assert body["error"] == "approval_conflict"
    assert "paint" in body["detail"]
    assert admin.rules.find_current() == []


def test_approving_an_unknown_batch_is_not_found(admin: _Admin) -> None:
    response = admin.client.post(f"/admin/batches/{uuid.uuid4()}/approve")

    assert response.status_code == 404
    assert response.json()["error"] == "not_found"


def test_approve_without_a_body_marks_no_alias(admin: _Admin) -> None:
    alias = AliasProposal("carton", "milk carton", "a milk carton")
    batch = admin.store(
        BatchProposals(rules=(_rule("carton"),), aliases=(alias,))
    )

    response = admin.client.post(f"/admin/batches/{batch.id}/approve")

    assert response.status_code == 200
    assert admin.marks() == {"milk carton": False}


def test_approve_marks_the_named_aliases_as_analogies(admin: _Admin) -> None:
    milk = AliasProposal("carton", "milk carton", "a milk carton")
    gift = AliasProposal("carton", "soiled gift carton", "a gift carton")
    batch = admin.store(
        BatchProposals(rules=(_rule("carton"),), aliases=(milk, gift))
    )

    response = admin.client.post(
        f"/admin/batches/{batch.id}/approve",
        json={"analogies": [str(gift.id)]},
    )

    assert response.status_code == 200
    assert admin.marks() == {"milk carton": False, "soiled gift carton": True}


def test_unknown_analogy_id_is_not_found(admin: _Admin) -> None:
    batch = admin.store(BatchProposals(rules=(_rule("carton"),)))
    unknown = uuid.uuid4()

    response = admin.client.post(
        f"/admin/batches/{batch.id}/approve",
        json={"analogies": [str(unknown)]},
    )

    assert response.status_code == 404
    body = response.json()
    assert body["error"] == "not_found"
    assert str(unknown) in body["detail"]
    assert admin.rules.find_current() == []


def test_an_approval_body_with_an_unknown_field_is_invalid(
    admin: _Admin,
) -> None:
    batch = admin.store(BatchProposals(rules=(_rule("carton"),)))

    response = admin.client.post(
        f"/admin/batches/{batch.id}/approve", json={"analogy": []}
    )

    assert response.status_code == 422
    assert admin.rules.find_current() == []


def test_rejecting_a_rule_marks_it_rejected(admin: _Admin) -> None:
    rule = _rule("carton")
    batch = admin.store(BatchProposals(rules=(rule,)))

    response = admin.client.post(
        f"/admin/batches/{batch.id}/rules/{rule.id}/reject"
    )

    assert response.status_code == 200
    assert [r["state"] for r in response.json()["rules"]] == ["rejected"]


def test_rejecting_an_unknown_rule_is_not_found(admin: _Admin) -> None:
    batch = admin.store(BatchProposals(rules=(_rule("carton"),)))

    response = admin.client.post(
        f"/admin/batches/{batch.id}/rules/{uuid.uuid4()}/reject"
    )

    assert response.status_code == 404


def test_rejecting_an_alias_marks_it_rejected(admin: _Admin) -> None:
    alias = AliasProposal("carton", "milk carton", "a milk carton")
    batch = admin.store(BatchProposals(aliases=(alias,)))

    response = admin.client.post(
        f"/admin/batches/{batch.id}/aliases/{alias.id}/reject"
    )

    assert response.status_code == 200
    assert [a["state"] for a in response.json()["aliases"]] == ["rejected"]


def test_approving_an_alias_jev_rejected_alone_marks_it_approved(
    admin: _Admin,
) -> None:
    alias = AliasProposal(
        "steel can", "soup can", "a soup can", AliasProposalState.JEV_REJECTED
    )
    batch = admin.store(BatchProposals(aliases=(alias,)))
    _ = admin.client.post(f"/admin/batches/{batch.id}/approve")

    response = admin.client.post(
        f"/admin/batches/{batch.id}/aliases/{alias.id}/approve"
    )

    assert response.status_code == 200
    assert [a["state"] for a in response.json()["aliases"]] == ["approved"]


def test_approving_an_alias_alone_as_analogy_marks_it(admin: _Admin) -> None:
    alias = AliasProposal(
        "carton",
        "gift carton",
        "a gift carton",
        AliasProposalState.JEV_REJECTED,
    )
    batch = admin.store(
        BatchProposals(rules=(_rule("carton"),), aliases=(alias,))
    )
    _ = admin.client.post(f"/admin/batches/{batch.id}/approve")

    response = admin.client.post(
        f"/admin/batches/{batch.id}/aliases/{alias.id}/approve",
        json={"analogy": True},
    )

    assert response.status_code == 200
    assert admin.marks() == {"gift carton": True}


def test_approving_alone_an_alias_of_a_pending_batch_is_a_conflict(
    admin: _Admin,
) -> None:
    alias = AliasProposal(
        "steel can", "soup can", "a soup can", AliasProposalState.JEV_REJECTED
    )
    batch = admin.store(BatchProposals(aliases=(alias,)))

    response = admin.client.post(
        f"/admin/batches/{batch.id}/aliases/{alias.id}/approve"
    )

    assert response.status_code == 409
    assert response.json()["error"] == "batch_wrong_state"


def test_approving_alone_an_alias_jev_passed_is_a_conflict(
    admin: _Admin,
) -> None:
    alias = AliasProposal("carton", "milk carton", "a milk carton")
    batch = admin.store(BatchProposals(aliases=(alias,)))
    _ = admin.client.post(f"/admin/batches/{batch.id}/approve")

    response = admin.client.post(
        f"/admin/batches/{batch.id}/aliases/{alias.id}/approve"
    )

    assert response.status_code == 409
    assert response.json()["error"] == "alias_not_rejected"


def test_approving_a_batch_whose_run_is_unfinished_is_a_conflict(
    admin: _Admin,
) -> None:
    running = IngestionBatch.start_from_source(
        id=IngestionBatchId(uuid.uuid4()),
        registered_source_id=admin.registered.id,
        model_id="claude-opus-5-5",
        prompt_version="extract_rules_v2",
        started_at=_AT,
    )
    admin.ingestion.save_batch(running)

    response = admin.client.post(f"/admin/batches/{running.id}/approve")

    assert response.status_code == 409
    assert response.json()["error"] == "run_not_finished"


# -- saving -------------------------------------------------------------------


class _CommitFails(Session):
    @override
    def commit(self) -> None:
        raise RuntimeError("commit failed")


@pytest.mark.integration
def test_a_step_that_cannot_be_saved_is_not_answered_as_done(
    db_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = sessionmaker(bind=db_engine, class_=_CommitFails)
    monkeypatch.setattr(db_session_module, "_SessionLocal", factory)
    client = TestClient(
        create_app(admin_enabled=True),
        base_url="http://localhost",
        raise_server_exceptions=False,
    )

    assert client.get("/admin/batches").status_code == 500


@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "rebound.test:8000"},
        {"Origin": "https://evil.test"},
        {"Origin": "null"},
        {"Origin": "http://["},
    ],
)
def test_a_request_from_elsewhere_is_refused(headers: dict[str, str]) -> None:
    app = create_app(admin_enabled=True)
    admin = _app_with_fakes(app)

    reply = admin.client.get("/admin/batches", headers=headers)

    assert reply.status_code == 403
    assert reply.json() == {"detail": "not_local"}


@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "app-backend:8000"},
        {"Host": "[::1]:8000"},
        {"Origin": "http://localhost:3000"},
    ],
)
def test_this_machines_own_names_are_served(headers: dict[str, str]) -> None:
    app = create_app(admin_enabled=True)
    admin = _app_with_fakes(app)

    reply = admin.client.get("/admin/batches", headers=headers)

    assert reply.status_code == 200
