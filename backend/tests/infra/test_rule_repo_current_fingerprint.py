"""PgRuleRepo.current_fingerprint: a change to anything a lookup answer
reads changes it (TR-20, D26)."""

import dataclasses
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import Session

from src.domain.knowledge_base.jurisdiction import Jurisdiction
from src.domain.knowledge_base.material import Material, MaterialAlias
from src.domain.knowledge_base.rule import Rule
from src.domain.knowledge_base.source import SourceDocument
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


@dataclasses.dataclass(frozen=True)
class _Seeded:
    session: Session
    place: Jurisdiction
    document: SourceDocument
    material: Material
    rule: Rule


def _seed(session: Session) -> _Seeded:
    suffix = uuid.uuid4().hex[:8]
    place = make_jurisdiction(slug=f"denver-{suffix}")
    PgJurisdictionRepo(session).save(place)
    document = make_source_document(
        jurisdiction_id=place.id, url=f"https://example.gov/{suffix}"
    )
    PgSourceDocumentRepo(session).save(document)
    material = make_material(slug=f"can-{suffix}")
    materials = PgMaterialRepo(session)
    materials.save(material)
    materials.save_alias(MaterialAlias(material.id, f"tin {suffix}"))
    rule = make_rule(
        jurisdiction_id=place.id,
        material_id=material.id,
        source_document_id=document.id,
    )
    PgRuleRepo(session).save(rule)
    session.flush()
    return _Seeded(session, place, document, material, rule)


def _replace_rule(s: _Seeded) -> None:
    new = make_rule(
        jurisdiction_id=s.place.id,
        material_id=s.material.id,
        source_document_id=s.document.id,
        source_quote="Cans go in the trash",
    )
    PgRuleRepo(s.session).replace(s.rule.id, new)


def _rename_material(s: _Seeded) -> None:
    PgMaterialRepo(s.session).save(
        dataclasses.replace(s.material, canonical_name="Beverage can")
    )


def _mark_alias_analogy(s: _Seeded) -> None:
    alias = PgMaterialRepo(s.session).find_aliases_for(s.material.id)[0]
    PgMaterialRepo(s.session).save_alias(
        dataclasses.replace(alias, analogy=True)
    )


def _refetch_source(s: _Seeded) -> None:
    PgSourceDocumentRepo(s.session).save(
        dataclasses.replace(
            s.document, fetched_at=datetime(2026, 12, 13, tzinfo=UTC)
        )
    )


def _change_help_link(s: _Seeded) -> None:
    PgJurisdictionRepo(s.session).save(
        dataclasses.replace(s.place, help_url="https://denver.gov/help")
    )


@pytest.mark.integration
def test_fingerprint_is_stable_while_nothing_changes(
    db_session: Session,
) -> None:
    _ = _seed(db_session)
    rules = PgRuleRepo(db_session)

    assert rules.current_fingerprint() == rules.current_fingerprint()


@pytest.mark.integration
@pytest.mark.parametrize(
    "change",
    [
        _replace_rule,
        _rename_material,
        _mark_alias_analogy,
        _refetch_source,
        _change_help_link,
    ],
)
def test_fingerprint_changes_with_what_an_answer_reads(
    db_session: Session, change: Callable[[_Seeded], None]
) -> None:
    seeded = _seed(db_session)
    rules = PgRuleRepo(db_session)
    before = rules.current_fingerprint()

    change(seeded)
    db_session.flush()

    assert rules.current_fingerprint() != before
