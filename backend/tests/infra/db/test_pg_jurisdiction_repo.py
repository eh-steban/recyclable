"""PgJurisdictionRepo: a place's parent, and its layers (AC-92)."""

import uuid

import pytest
from sqlalchemy.orm import Session

from src.domain.knowledge_base.jurisdiction import JurisdictionType
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from tests.utils.builders.knowledge_base import make_jurisdiction


@pytest.mark.integration
def test_denver_s_layers_are_denver_then_colorado(db_session: Session) -> None:
    repo = PgJurisdictionRepo(db_session)
    suffix = uuid.uuid4().hex[:8]
    colorado = make_jurisdiction(
        slug=f"colorado-{suffix}", name="Colorado", type=JurisdictionType.STATE
    )
    denver = make_jurisdiction(slug=f"denver-{suffix}", parent_id=colorado.id)
    repo.save(colorado)
    repo.save(denver)
    db_session.flush()

    layers = repo.find_layers(denver.slug)

    assert [p.id for p in layers] == [denver.id, colorado.id]
    assert layers[0].parent_id == colorado.id
    assert layers[1].parent_id is None


@pytest.mark.integration
def test_saving_a_stored_place_again_sets_its_parent(
    db_session: Session,
) -> None:
    repo = PgJurisdictionRepo(db_session)
    suffix = uuid.uuid4().hex[:8]
    colorado = make_jurisdiction(
        slug=f"colorado-{suffix}", name="Colorado", type=JurisdictionType.STATE
    )
    denver = make_jurisdiction(slug=f"denver-{suffix}")
    repo.save(colorado)
    repo.save(denver)
    db_session.flush()

    repo.save(
        make_jurisdiction(id=denver.id, slug=denver.slug, parent_id=colorado.id)
    )
    db_session.flush()
    db_session.expire_all()

    stored = repo.find_by_slug(denver.slug)
    assert stored is not None
    assert stored.parent_id == colorado.id


@pytest.mark.integration
def test_an_unknown_slug_has_no_layers(db_session: Session) -> None:
    assert PgJurisdictionRepo(db_session).find_layers("nowhere-us") == []
