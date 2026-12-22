"""PgMaterialRepo: the materials a current rule is about (AC-96)."""

import dataclasses
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import Session

from src.domain.knowledge_base.material import MaterialAlias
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
def test_only_materials_with_a_current_rule_are_found(
    db_session: Session,
) -> None:
    suffix = uuid.uuid4().hex[:8]
    place = make_jurisdiction(slug=f"colorado-{suffix}")
    PgJurisdictionRepo(db_session).save(place)
    document = make_source_document(
        jurisdiction_id=place.id, url=f"https://example.gov/{suffix}"
    )
    PgSourceDocumentRepo(db_session).save(document)
    materials = PgMaterialRepo(db_session)
    ruled = make_material(slug=f"pp-rigid-{suffix}")
    retired = make_material(slug=f"retired-{suffix}")
    unruled = make_material(slug=f"unruled-{suffix}")
    for material in (ruled, retired, unruled):
        materials.save(material)
    rules = PgRuleRepo(db_session)
    rules.save(
        make_rule(
            jurisdiction_id=place.id,
            material_id=ruled.id,
            source_document_id=document.id,
        )
    )
    gone = make_rule(
        jurisdiction_id=place.id,
        material_id=retired.id,
        source_document_id=document.id,
    )
    rules.save(gone)
    db_session.flush()
    rules.retire(gone.id, datetime(2026, 12, 14, tzinfo=UTC))
    db_session.flush()

    found = {m.id for m in materials.find_with_current_rule()}

    assert ruled.id in found
    assert retired.id not in found
    assert unruled.id not in found


@pytest.mark.integration
def test_find_by_name_matches_an_alias_ignoring_case(
    db_session: Session,
) -> None:
    suffix = uuid.uuid4().hex[:8]
    materials = PgMaterialRepo(db_session)
    pp = make_material(
        slug=f"pp-rigid-{suffix}",
        canonical_name=f"Polypropylene Rigid Packaging {suffix}",
    )
    can = make_material(
        slug=f"aluminum-can-{suffix}", canonical_name=f"aluminum can {suffix}"
    )
    other = make_material(slug=f"steel-can-{suffix}")
    for material in (pp, can, other):
        materials.save(material)
    materials.save_alias(
        MaterialAlias(material_id=pp.id, alias=f"Yogurt Tub {suffix}")
    )
    db_session.flush()

    by_alias = materials.find_by_name(f"  yogurt   TUB {suffix} ")
    by_name = materials.find_by_name(f"Aluminum Can {suffix}")

    assert [m.id for m in by_alias] == [pp.id]
    assert [m.id for m in by_name] == [can.id]


@pytest.mark.integration
def test_alias_analogy_mark_round_trips(db_session: Session) -> None:
    suffix = uuid.uuid4().hex[:8]
    materials = PgMaterialRepo(db_session)
    pizza = make_material(slug=f"pizza-box-{suffix}")
    materials.save(pizza)
    materials.save_alias(
        MaterialAlias(material_id=pizza.id, alias="soiled gift box")
    )
    materials.save_alias(
        MaterialAlias(material_id=pizza.id, alias="greasy box", analogy=True)
    )
    db_session.flush()
    materials.save_alias(
        MaterialAlias(
            material_id=pizza.id, alias="soiled gift box", analogy=True
        )
    )
    materials.save_alias(
        MaterialAlias(material_id=pizza.id, alias="greasy box")
    )
    db_session.flush()
    db_session.expire_all()

    marks = {a.alias: a.analogy for a in materials.find_aliases_for(pizza.id)}

    assert marks == {"soiled gift box": True, "greasy box": False}


@pytest.mark.integration
def test_find_on_place_holds_ruled_materials_and_their_parents(
    db_session: Session,
) -> None:
    suffix = uuid.uuid4().hex[:8]
    place = make_jurisdiction(slug=f"denver-{suffix}")
    PgJurisdictionRepo(db_session).save(place)
    document = make_source_document(
        jurisdiction_id=place.id, url=f"https://example.gov/{suffix}"
    )
    PgSourceDocumentRepo(db_session).save(document)
    materials = PgMaterialRepo(db_session)
    box = make_material(slug=f"box-{suffix}")
    pizza = make_material(slug=f"pizza-box-{suffix}", parent_id=box.id)
    other = make_material(slug=f"other-{suffix}")
    for material in (box, pizza, other):
        materials.save(material)
    materials.save_alias(MaterialAlias(pizza.id, "greasy box", analogy=True))
    materials.save_alias(MaterialAlias(other.id, "other thing"))
    PgRuleRepo(db_session).save(
        make_rule(
            jurisdiction_id=place.id,
            material_id=pizza.id,
            source_document_id=document.id,
        )
    )
    db_session.flush()

    on_place = materials.find_on_place(place.id)
    aliases = materials.find_aliases_of([pizza.id])

    assert {m.id for m in on_place} == {box.id, pizza.id}
    assert aliases == [MaterialAlias(pizza.id, "greasy box", analogy=True)]


@pytest.mark.integration
def test_a_materials_place_in_the_taxonomy_round_trips(
    db_session: Session,
) -> None:
    materials = PgMaterialRepo(db_session)
    before = make_material(slug=f"straw-{uuid.uuid4().hex[:8]}")
    materials.save(before)
    placed = dataclasses.replace(before, form="straw", made_of="plastic")

    materials.save(placed)
    db_session.flush()
    db_session.expire_all()

    assert materials.find_by_id(before.id) == placed
