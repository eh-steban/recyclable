"""PgRuleRepo.qualifier_words: the words of current rules' qualifiers."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import Session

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
def test_qualifier_words_come_from_current_qualifiers_only(
    db_session: Session,
) -> None:
    suffix = uuid.uuid4().hex[:8]
    place = make_jurisdiction(slug=f"denver-{suffix}")
    PgJurisdictionRepo(db_session).save(place)
    document = make_source_document(
        jurisdiction_id=place.id, url=f"https://example.gov/{suffix}"
    )
    PgSourceDocumentRepo(db_session).save(document)
    paper = make_material(slug=f"paper-{suffix}")
    PgMaterialRepo(db_session).save(paper)
    rules = PgRuleRepo(db_session)
    current = make_rule(
        jurisdiction_id=place.id,
        material_id=paper.id,
        source_document_id=document.id,
        qualifier=f"Wet{suffix} or GREASY{suffix}",
        source_quote=f"Paper with a lid{suffix} goes in the trash",
        preparation_steps=(f"Remove the cap{suffix}",),
    )
    retired = make_rule(
        jurisdiction_id=place.id,
        material_id=paper.id,
        source_document_id=document.id,
        qualifier=f"rusty{suffix}",
    )
    for rule in (current, retired):
        rules.save(rule)
    db_session.flush()
    rules.retire(retired.id, datetime(2026, 12, 14, tzinfo=UTC))
    db_session.flush()

    words = rules.qualifier_words()

    assert {f"wet{suffix}", f"greasy{suffix}"} <= words
    assert f"rusty{suffix}" not in words
    assert f"lid{suffix}" not in words
    assert f"cap{suffix}" not in words
