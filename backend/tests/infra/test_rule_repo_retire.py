"""PgRuleRepo.retire and the current-rule finders (TR-18, AC-83, AC-84)."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import Session

from src.domain.exceptions import RuleNotCurrentError
from src.domain.knowledge_base.rule import Rule, RuleId
from src.infra.db.models.rule import RuleORM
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


def _stored_rule(session: Session, quote: str = "Cartons.") -> Rule:
    place = make_jurisdiction(slug=f"place-{uuid.uuid4()}")
    PgJurisdictionRepo(session).save(place)
    material = make_material(slug=f"carton-{uuid.uuid4()}")
    PgMaterialRepo(session).save(material)
    source = make_source_document(
        jurisdiction_id=place.id, url=f"https://example.gov/{uuid.uuid4()}"
    )
    PgSourceDocumentRepo(session).save(source)
    rule = make_rule(
        jurisdiction_id=place.id,
        material_id=material.id,
        source_document_id=source.id,
        source_quote=quote,
    )
    PgRuleRepo(session).save(rule)
    return rule


def _twin(rule: Rule, quote: str) -> Rule:
    return make_rule(
        jurisdiction_id=rule.jurisdiction_id,
        material_id=rule.material_id,
        source_document_id=rule.source_document_id,
        source_quote=quote,
    )


def test_a_retired_rule_is_kept_marked_retired(db_session: Session) -> None:
    repo = PgRuleRepo(db_session)
    rule = _stored_rule(db_session)

    repo.retire(rule.id, _AT)

    db_session.expire_all()
    kept = repo.find_by_id(rule.id)
    assert kept is not None
    assert kept.retired_at == _AT
    assert kept.source_quote == "Cartons."
    assert kept.superseded_by is None


def test_no_current_rule_finder_returns_a_retired_rule(
    db_session: Session,
) -> None:
    repo = PgRuleRepo(db_session)
    rule = _stored_rule(db_session)

    repo.retire(rule.id, _AT)

    assert repo.find_for(rule.jurisdiction_id, rule.material_id) == []
    assert repo.find_for_jurisdiction(rule.jurisdiction_id) == []
    assert rule.id not in {r.id for r in repo.find_current()}


def test_retiring_a_retired_rule_raises(db_session: Session) -> None:
    repo = PgRuleRepo(db_session)
    rule = _stored_rule(db_session)
    repo.retire(rule.id, _AT)

    with pytest.raises(RuleNotCurrentError):
        repo.retire(rule.id, datetime(2026, 12, 14, tzinfo=UTC))

    db_session.expire_all()
    row = db_session.get(RuleORM, rule.id.value)
    assert row is not None
    assert row.retired_at == _AT


def test_retiring_a_missing_rule_raises(db_session: Session) -> None:
    with pytest.raises(RuleNotCurrentError):
        PgRuleRepo(db_session).retire(RuleId(uuid.uuid4()), _AT)


def test_a_retired_rule_cannot_be_replaced(db_session: Session) -> None:
    repo = PgRuleRepo(db_session)
    rule = _stored_rule(db_session)
    repo.retire(rule.id, _AT)
    new = _twin(rule, "Cartons go in the trash.")

    with pytest.raises(RuleNotCurrentError):
        repo.replace(rule.id, new)

    assert repo.find_by_id(new.id) is None


def test_a_new_rule_may_take_a_retired_rules_key(db_session: Session) -> None:
    repo = PgRuleRepo(db_session)
    rule = _stored_rule(db_session)
    repo.retire(rule.id, _AT)
    new = _twin(rule, "Cartons go in the trash.")

    repo.save(new)

    assert repo.find_for(rule.jurisdiction_id, rule.material_id) == [new]
    retired = repo.find_by_id(rule.id)
    assert retired is not None
    assert retired.source_quote == "Cartons."
