"""ReviewBatch on Postgres: one transaction, and none on a conflict.

Approving Denver's batch over its hand-seeded rule replaces that rule
and makes the new one current, and every deferred key holds once
checked (TR-23, AC-68). A batch that would leave two current rules on
one key writes nothing (TR-09, INV-DATA-002).
"""

import dataclasses
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from src.application.review_batch import ReviewBatch
from src.domain.exceptions import ApprovalConflictError
from src.domain.ingestion.proposals import (
    AliasProposal,
    BatchProposals,
    BatchState,
    CatchAllProposal,
    IngestionBatch,
    ParentMaterialProposal,
    RuleProposal,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    SourceLayer,
)
from src.domain.knowledge_base.material import Material, MaterialCategory
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
    Disposition,
    Rule,
    RuleId,
    StepSource,
)
from src.domain.knowledge_base.source import SourceDocument
from src.infra.db.models.material import MaterialORM
from src.infra.db.models.material_alias import MaterialAliasORM
from src.infra.db.models.rule import RuleORM
from src.infra.db.repos.catch_all_repo import PgCatchAllRepo
from src.infra.db.repos.ingestion_repo import PgIngestionRepo
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.repos.material_repo import PgMaterialRepo
from src.infra.db.repos.rule_repo import PgRuleRepo
from src.infra.db.repos.source_document_repo import PgSourceDocumentRepo
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_material,
    make_rule,
    make_source_document,
)

_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class _Denver:
    registered: RegisteredSource
    document: SourceDocument
    aluminum: Material
    seeded: Rule


def _denver(session: Session) -> _Denver:
    place = make_jurisdiction(slug=f"denver-{uuid.uuid4()}")
    PgJurisdictionRepo(session).save(place)
    url = f"https://www.denvergov.org/{uuid.uuid4()}"
    document = make_source_document(
        jurisdiction_id=place.id,
        url=url,
        source_text="aluminum can, steel can, carton, glass jar. Not listed.",
    )
    PgSourceDocumentRepo(session).save(document)
    aluminum = make_material(
        slug=f"aluminum-cans-{uuid.uuid4()}",
        canonical_name="Aluminum beverage can",
        category=MaterialCategory.METAL,
    )
    PgMaterialRepo(session).save(aluminum)
    seeded = make_rule(
        jurisdiction_id=place.id,
        material_id=aluminum.id,
        source_document_id=document.id,
        source_quote="Aluminum cans",
    )
    PgRuleRepo(session).save(seeded)
    ingestion = PgIngestionRepo(session)
    registered = RegisteredSource(
        id=ingestion.next_registered_source_id(),
        url=url,
        jurisdiction_id=place.id,
        layer=SourceLayer.LOCAL,
        region="Colorado",
    )
    ingestion.save_registered_source(registered)
    return _Denver(registered, document, aluminum, seeded)


def _proposal(
    material: str,
    *,
    slug: str | None = None,
    replaces: RuleId | None = None,
) -> RuleProposal:
    return RuleProposal(
        material=material,
        material_slug=slug,
        source_wording=material,
        stated_support=f"{material}s are taken",
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
        quote=material,
        replaces_rule_id=replaces,
    )


def _stored_batch(
    session: Session, denver: _Denver, proposals: BatchProposals
) -> IngestionBatch:
    repo = PgIngestionRepo(session)
    batch = IngestionBatch.start_from_source(
        id=repo.next_batch_id(),
        registered_source_id=denver.registered.id,
        model_id="claude-opus-5-5",
        prompt_version="extract_rules_v2",
        started_at=_AT,
    ).finish(proposals, _AT)
    repo.save_batch(batch)
    return batch


def _use_case(session: Session) -> ReviewBatch:
    return ReviewBatch(
        ingestion_repo=PgIngestionRepo(session),
        source_repo=PgSourceDocumentRepo(session),
        material_repo=PgMaterialRepo(session),
        rule_repo=PgRuleRepo(session),
        catch_all_repo=PgCatchAllRepo(session),
    )


def _count(session: Session, model: type[object]) -> int:
    return session.execute(select(func.count()).select_from(model)).scalar_one()


def test_approving_over_a_hand_seeded_rule_replaces_it(
    db_session: Session,
) -> None:
    denver = _denver(db_session)
    replacement = _proposal(
        "aluminum can",
        slug=denver.aluminum.slug,
        replaces=denver.seeded.id,
    )
    soda = AliasProposal("aluminum can", "soda can", "a soda can")
    batch = _stored_batch(
        db_session,
        denver,
        BatchProposals(
            rules=(replacement, _proposal("steel can")),
            aliases=(soda,),
            parents=(
                ParentMaterialProposal(
                    "metal can", ("aluminum can", "steel can")
                ),
            ),
            catch_alls=(CatchAllProposal("unlisted", quote="Not listed."),),
        ),
    )

    approved = _use_case(db_session).approve(batch.id)
    _ = db_session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))

    rules = PgRuleRepo(db_session)
    [current] = rules.find_for(
        denver.registered.jurisdiction_id, denver.aluminum.id
    )
    assert current.extraction_id == replacement.id
    old = rules.find_by_id(denver.seeded.id)
    assert old is not None
    assert old.superseded_by == current.id
    renamed = PgMaterialRepo(db_session).find_by_id(denver.aluminum.id)
    assert renamed is not None
    assert (renamed.canonical_name, renamed.slug) == (
        "aluminum can",
        denver.aluminum.slug,
    )
    assert renamed.parent_id is not None
    assert [
        (a.alias, a.proposal_id)
        for a in PgMaterialRepo(db_session).find_aliases_for(denver.aluminum.id)
    ] == [("soda can", soda.id)]
    line = PgCatchAllRepo(db_session).find_for_source(denver.document.id)
    assert line is not None
    assert line.quote == "Not listed."
    stored = PgIngestionRepo(db_session).find_batch(batch.id)
    assert stored is not None
    assert stored.state is BatchState.APPROVED
    assert stored == approved


def test_a_conflicting_batch_writes_nothing(db_session: Session) -> None:
    denver = _denver(db_session)
    batch = _stored_batch(
        db_session,
        denver,
        BatchProposals(
            rules=(_proposal("paint"), _proposal("paint")),
            aliases=(AliasProposal("paint", "latex paint", "latex paint"),),
        ),
    )
    db_session.flush()
    counts = [
        _count(db_session, model)
        for model in (RuleORM, MaterialORM, MaterialAliasORM)
    ]

    with pytest.raises(ApprovalConflictError):
        _ = _use_case(db_session).approve(batch.id)

    assert [
        _count(db_session, model)
        for model in (RuleORM, MaterialORM, MaterialAliasORM)
    ] == counts
    stored = PgIngestionRepo(db_session).find_batch(batch.id)
    assert stored is not None
    assert stored.state is BatchState.PENDING


def test_a_borrowed_step_is_stored_with_its_page(db_session: Session) -> None:
    denver = _denver(db_session)
    faq = make_source_document(
        jurisdiction_id=denver.document.jurisdiction_id,
        url=f"https://www.denvergov.org/{uuid.uuid4()}",
    )
    PgSourceDocumentRepo(db_session).save(faq)
    rules = PgRuleRepo(db_session)
    borrowed = dataclasses.replace(
        denver.seeded,
        preparation_steps=("Empty it.",),
        step_sources=(StepSource("Empty it.", faq.id),),
    )

    rules.save(borrowed)
    db_session.expire_all()

    assert rules.find_by_id(denver.seeded.id) == borrowed
