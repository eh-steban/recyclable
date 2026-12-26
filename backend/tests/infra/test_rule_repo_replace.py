"""PgRuleRepo.replace and the current-rule index (TR-23, TR-24, AC-64).

`replace` marks the old row replaced, then inserts the new one: the old
row keeps its content, and only the new one is current (INV-DATA-001,
INV-AUTH-002). The index allows one current rule per (place, material,
qualifier, effective date), a missing qualifier or date counting as one
value (INV-DATA-002, D43).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.domain.exceptions import DuplicateAggregateError, RuleNotCurrentError
from src.domain.ingestion.proposals import (
    BatchProposals,
    IngestionBatch,
    RuleProposal,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    SourceLayer,
)
from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.material import MaterialId
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
    Disposition,
    Rule,
    RuleId,
)
from src.domain.knowledge_base.source import SourceId
from src.infra.db.models.rule import RuleORM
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


@dataclass(frozen=True, slots=True)
class _Key:
    place: JurisdictionId
    material: MaterialId
    source: SourceId


def _stored_key(session: Session) -> _Key:
    place = make_jurisdiction(slug=f"place-{uuid.uuid4()}")
    PgJurisdictionRepo(session).save(place)
    material = make_material(slug=f"carton-{uuid.uuid4()}")
    PgMaterialRepo(session).save(material)
    source = make_source_document(
        jurisdiction_id=place.id, url=f"https://example.gov/{uuid.uuid4()}"
    )
    PgSourceDocumentRepo(session).save(source)
    return _Key(place.id, material.id, source.id)


def _rule_on(
    key: _Key,
    *,
    quote: str = "Cartons are accepted.",
    disposition: Disposition = Disposition.CURBSIDE_RECYCLE,
    effective_from: date | None = None,
    extraction_id: uuid.UUID | None = None,
    qualifier: str | None = None,
) -> Rule:
    return make_rule(
        jurisdiction_id=key.place,
        material_id=key.material,
        source_document_id=key.source,
        source_quote=quote,
        disposition=disposition,
        effective_from=effective_from,
        extraction_id=extraction_id,
        qualifier=qualifier,
    )


def _stored_proposal(session: Session, place: JurisdictionId) -> uuid.UUID:
    """Store a finished batch holding one rule proposal; return its id."""
    repo = PgIngestionRepo(session)
    source = RegisteredSource(
        id=repo.next_registered_source_id(),
        url=f"https://example.gov/{uuid.uuid4()}",
        jurisdiction_id=place,
        layer=SourceLayer.LOCAL,
        region="Colorado",
    )
    repo.save_registered_source(source)
    at = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
    proposal = RuleProposal(
        material="carton",
        source_wording="Cartons",
        stated_support="cartons are taken",
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
        quote="Cartons",
    )
    batch = IngestionBatch.start_from_source(
        id=repo.next_batch_id(),
        registered_source_id=source.id,
        model_id="claude-opus-5-5",
        prompt_version="extract_rules_v2",
        started_at=at,
    ).finish(BatchProposals(rules=(proposal,)), at)
    repo.save_batch(batch)
    return proposal.id


def _row(session: Session, rule_id: RuleId) -> RuleORM:
    session.expire_all()
    row = session.get(RuleORM, rule_id.value)
    assert row is not None
    return row


def test_replace_keeps_the_old_row_unchanged_and_marked_replaced(
    db_session: Session,
) -> None:
    repo = PgRuleRepo(db_session)
    key = _stored_key(db_session)
    old = _rule_on(key)
    repo.save(old)
    new = _rule_on(
        key, quote="Cartons go in the trash.", disposition=Disposition.LANDFILL
    )

    repo.replace(old.id, new)

    kept = _row(db_session, old.id)
    assert kept.superseded_by == new.id.value
    assert kept.source_quote == "Cartons are accepted."
    assert kept.disposition == "curbside_recycle"
    assert repo.find_for(key.place, key.material) == [new]


def test_both_rows_exist_after_a_replace(db_session: Session) -> None:
    repo = PgRuleRepo(db_session)
    key = _stored_key(db_session)
    old = _rule_on(key)
    repo.save(old)
    new = _rule_on(key, quote="Cartons go in the trash.")

    repo.replace(old.id, new)

    ids = db_session.execute(
        select(RuleORM.id).where(RuleORM.material_id == key.material.value)
    ).scalars()
    assert set(ids) == {old.id.value, new.id.value}


def test_replacing_a_rule_already_replaced_raises_and_writes_nothing(
    db_session: Session,
) -> None:
    repo = PgRuleRepo(db_session)
    key = _stored_key(db_session)
    old = _rule_on(key)
    repo.save(old)
    first = _rule_on(key, quote="Cartons go in the trash.")
    repo.replace(old.id, first)
    second = _rule_on(key, quote="Cartons go to compost.")

    with pytest.raises(RuleNotCurrentError):
        repo.replace(old.id, second)

    assert repo.find_by_id(second.id) is None
    assert _row(db_session, old.id).superseded_by == first.id.value


def test_replacing_a_missing_rule_raises_and_writes_nothing(
    db_session: Session,
) -> None:
    repo = PgRuleRepo(db_session)
    key = _stored_key(db_session)
    old = _rule_on(key)
    repo.save(old)
    new = _rule_on(key, quote="Cartons go in the trash.")

    with pytest.raises(RuleNotCurrentError):
        repo.replace(RuleId(uuid.uuid4()), new)

    assert repo.find_by_id(new.id) is None
    assert repo.find_for(key.place, key.material) == [old]


def test_a_rule_round_trips_its_extraction_record(db_session: Session) -> None:
    repo = PgRuleRepo(db_session)
    key = _stored_key(db_session)
    proposal_id = _stored_proposal(db_session, key.place)
    rule = _rule_on(key, extraction_id=proposal_id)

    repo.save(rule)

    found = repo.find_by_id(rule.id)
    assert found is not None
    assert found.extraction_id == proposal_id


def test_two_current_rules_without_a_date_on_one_key_are_refused(
    db_session: Session,
) -> None:
    key = _stored_key(db_session)
    PgRuleRepo(db_session).save(_rule_on(key))
    twin = _rule_on(key, quote="Cartons are not accepted.")

    with pytest.raises(IntegrityError):
        _ = db_session.execute(
            insert(RuleORM).values(
                id=twin.id.value,
                jurisdiction_id=key.place.value,
                material_id=key.material.value,
                disposition="landfill",
                accepted_status="accepted",
                source_document_id=key.source.value,
                source_quote=twin.source_quote,
            )
        )


def test_current_rules_with_other_effective_dates_may_coexist(
    db_session: Session,
) -> None:
    repo = PgRuleRepo(db_session)
    key = _stored_key(db_session)
    old = _rule_on(key, effective_from=date(2026, 1, 1))
    repo.save(old)
    later = _rule_on(key, effective_from=date(2027, 1, 1))

    repo.save(later)

    current = repo.find_for_jurisdiction(key.place)
    assert {r.id for r in current} == {old.id, later.id}


def test_save_rewrites_the_current_rule_on_its_key_in_place(
    db_session: Session,
) -> None:
    repo = PgRuleRepo(db_session)
    key = _stored_key(db_session)
    repo.save(_rule_on(key, effective_from=date(2026, 1, 1)))
    rewritten = _rule_on(
        key,
        quote="Cartons go in the trash.",
        effective_from=date(2026, 1, 1),
    )

    repo.save(rewritten)

    [current] = repo.find_for(key.place, key.material)
    assert current.source_quote == "Cartons go in the trash."


def test_current_rules_told_apart_by_qualifier_may_coexist(
    db_session: Session,
) -> None:
    repo = PgRuleRepo(db_session)
    key = _stored_key(db_session)
    small = _rule_on(key, qualifier="up to 5 gallons")
    large = _rule_on(key, qualifier="over 5 gallons")
    repo.save(small)

    repo.save(large)

    current = repo.find_for_jurisdiction(key.place)
    assert {(r.id, r.qualifier) for r in current} == {
        (small.id, "up to 5 gallons"),
        (large.id, "over 5 gallons"),
    }


def test_two_current_rules_with_one_qualifier_on_one_key_are_refused(
    db_session: Session,
) -> None:
    key = _stored_key(db_session)
    PgRuleRepo(db_session).save(_rule_on(key, qualifier="lids"))
    twin = _rule_on(key, quote="Lids are not accepted.", qualifier="lids")

    with pytest.raises(IntegrityError):
        _ = db_session.execute(
            insert(RuleORM).values(
                id=twin.id.value,
                jurisdiction_id=key.place.value,
                material_id=key.material.value,
                qualifier="lids",
                disposition="landfill",
                accepted_status="accepted",
                source_document_id=key.source.value,
                source_quote=twin.source_quote,
            )
        )


def test_save_rewrites_the_current_rule_on_its_qualified_key_in_place(
    db_session: Session,
) -> None:
    repo = PgRuleRepo(db_session)
    key = _stored_key(db_session)
    repo.save(_rule_on(key, qualifier="lids"))
    rewritten = _rule_on(key, quote="Lids go in the trash.", qualifier="lids")

    repo.save(rewritten)

    [current] = repo.find_for_jurisdiction(key.place)
    assert current.source_quote == "Lids go in the trash."
    assert current.qualifier == "lids"


def test_add_never_rewrites_the_current_rule_on_its_key(
    db_session: Session,
) -> None:
    repo = PgRuleRepo(db_session)
    key = _stored_key(db_session)
    first = _rule_on(key)
    repo.add(first)

    with pytest.raises(DuplicateAggregateError), db_session.begin_nested():
        repo.add(_rule_on(key, quote="Cartons go in the trash."))

    [current] = repo.find_for(key.place, key.material)
    assert current == first
