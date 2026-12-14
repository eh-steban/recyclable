"""PgRuleRepo.find_all_for: every current rule on one place and material."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import Session

from src.domain.knowledge_base.rule import Rule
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


@pytest.mark.integration
def test_find_all_for_returns_every_current_rule_on_the_tuple(
    db_session: Session,
) -> None:
    suffix = uuid.uuid4().hex[:8]
    place = make_jurisdiction(slug=f"denver-{suffix}")
    PgJurisdictionRepo(db_session).save(place)
    document = make_source_document(
        jurisdiction_id=place.id, url=f"https://example.gov/{suffix}"
    )
    PgSourceDocumentRepo(db_session).save(document)
    paint = make_material(slug=f"paint-{suffix}")
    PgMaterialRepo(db_session).save(paint)
    rules = PgRuleRepo(db_session)

    def on_paint(qualifier: str | None) -> Rule:
        rule = make_rule(
            jurisdiction_id=place.id,
            material_id=paint.id,
            source_document_id=document.id,
            qualifier=qualifier,
        )
        rules.save(rule)
        db_session.flush()
        return rule

    unqualified = on_paint(None)
    small = on_paint("up to 5 gallons")
    large = on_paint("over 5 gallons")
    replaced = on_paint("latex")
    retired = on_paint("oil based")
    successor = make_rule(
        jurisdiction_id=place.id,
        material_id=paint.id,
        source_document_id=document.id,
        qualifier="latex",
        source_quote="Latex paint goes to drop-off.",
    )
    rules.replace(replaced.id, successor)
    rules.retire(retired.id, datetime(2026, 12, 14, tzinfo=UTC))
    db_session.flush()

    found = {r.id for r in rules.find_all_for(place.id, paint.id)}

    assert found == {unqualified.id, small.id, large.id, successor.id}
