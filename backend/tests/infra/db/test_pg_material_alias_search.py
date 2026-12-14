"""Postgres integration tests for PgMaterialAliasSearch.

Requires a live Postgres with the pg_trgm extension and migration 0004
applied. Skipped when the database is unreachable (via the ``db_session``
fixture in conftest.py).

These tests verify that PgMaterialAliasSearch correctly:
  - Returns per-material MAX(similarity) ordered descending.
  - Excludes materials with similarity == 0 (HAVING MAX > 0).
  - Collapses multiple aliases for the same material to their max score.
  - Returns an empty list when no aliases match.

Isolation strategy: each test gets the shared function-scoped ``db_session``
from the root conftest, which is bound to a connection-level transaction
that is rolled back on teardown.  Test rows never reach the DB and the
suite is correct regardless of pre-existing seed data.
"""

import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from src.domain.knowledge_base.material import MaterialCategory, MaterialId
from src.domain.knowledge_base.material_normalizer import (
    TRIGRAM_SIMILARITY_THRESHOLD,
)
from src.infra.db.models.material_alias import MaterialAliasORM
from src.infra.db.repos.jurisdiction_repo import PgJurisdictionRepo
from src.infra.db.repos.material_alias_search import PgMaterialAliasSearch
from src.infra.db.repos.rule_repo import PgRuleRepo
from src.infra.db.repos.source_document_repo import PgSourceDocumentRepo
from tests.utils.builders.knowledge_base import (
    make_jurisdiction,
    make_rule,
    make_source_document,
)

# SQL strings extracted to avoid implicit-string-concatenation warnings.
_SQL_INSERT_MATERIAL = (
    "INSERT INTO materials (id, canonical_name, slug, category)"
    " VALUES (:id, :name, :slug, :cat)"
)
_SQL_INSERT_ALIAS = (
    "INSERT INTO material_aliases (id, material_id, alias, weight)"
    " VALUES (:id, :mid, :alias, :weight)"
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _insert_material(
    session: Session,
    name: str,
) -> MaterialId:
    mat_id = uuid.uuid4()
    slug = name.lower().replace(" ", "-")
    session.execute(
        text(_SQL_INSERT_MATERIAL),
        {
            "id": mat_id,
            "name": name,
            "slug": slug,
            "cat": MaterialCategory.OTHER.value,
        },
    )
    session.flush()
    return MaterialId(mat_id)


def _insert_alias(
    session: Session,
    material_id: MaterialId,
    alias: str,
    weight: float = 1.0,
) -> None:
    session.execute(
        text(_SQL_INSERT_ALIAS),
        {
            "id": uuid.uuid4(),
            "mid": material_id.value,
            "alias": alias,
            "weight": weight,
        },
    )
    session.flush()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_search_returns_ordered_by_similarity_desc(
    db_session: Session,
) -> None:
    """Results are ordered by max_sim descending."""
    mat_a = _insert_material(db_session, "Cardboard")
    mat_b = _insert_material(db_session, "Carpet")
    _insert_alias(db_session, mat_a, "cardboard")
    _insert_alias(db_session, mat_b, "carpet")

    adapter = PgMaterialAliasSearch(db_session)
    results = adapter.search("cardboard")

    assert len(results) >= 1
    sims = [sim for _, sim in results]
    assert sims == sorted(sims, reverse=True)


@pytest.mark.integration
def test_search_matches_alias_embedded_in_natural_language_query(
    db_session: Session,
) -> None:
    """A short alias must clear the trust threshold against a full question.

    Real queries embed the material phrase in a sentence ("Can I recycle
    aluminum cans in Denver?"). Plain similarity() dilutes a short alias
    against the long query well below the normalizer's trust threshold,
    sending every query to the Haiku fallback; word_similarity()
    (best-extent match) is required so the trigram step resolves.
    """
    mat = _insert_material(db_session, "Aluminum Cans")
    _insert_alias(db_session, mat, "aluminum can")

    adapter = PgMaterialAliasSearch(db_session)
    results = adapter.search("Can I recycle aluminum cans in Denver?")

    scores = {mid: sim for mid, sim in results}
    assert mat in scores, "alias did not match the natural-language query"
    assert scores[mat] >= TRIGRAM_SIMILARITY_THRESHOLD, (
        f"score {scores[mat]:.3f} below trust threshold "
        f"{TRIGRAM_SIMILARITY_THRESHOLD}"
    )


@pytest.mark.integration
def test_search_excludes_zero_similarity(
    db_session: Session,
) -> None:
    """Materials whose alias has zero pg_trgm similarity are excluded."""
    mat_a = _insert_material(db_session, "Cardboard")
    _insert_alias(db_session, mat_a, "cardboard")

    adapter = PgMaterialAliasSearch(db_session)
    # "zzzzzzzqqqqq" has zero trigram overlap with "cardboard"
    results = adapter.search("zzzzzzzqqqqq")

    result_ids = {mid for mid, _ in results}
    assert mat_a not in result_ids


@pytest.mark.integration
def test_search_collapses_multi_alias_to_max(
    db_session: Session,
) -> None:
    """Multiple aliases for one material -> one row, using MAX sim.

    Uses aliases with deliberately different trigram distances to
    "cardboard" so MAX vs MIN is distinguishable:
      - "cardboard" is a near-exact match (high similarity)
      - "xyz"       has near-zero similarity

    The returned score must equal the MAX alias similarity, not the MIN.
    """
    mat_a = _insert_material(db_session, "Cardboard")
    # High-similarity alias
    _insert_alias(db_session, mat_a, "cardboard")
    # Low-similarity alias -- "xyz" has near-zero trigram overlap
    _insert_alias(db_session, mat_a, "xyz")

    adapter = PgMaterialAliasSearch(db_session)
    results = adapter.search("cardboard")

    mat_a_rows = [(mid, sim) for mid, sim in results if mid == mat_a]
    # Exactly one row for mat_a (collapsed)
    assert len(mat_a_rows) == 1
    _, reported_sim = mat_a_rows[0]

    # The reported similarity must be the MAX of the two aliases.
    # Calculate individual alias similarities for comparison.
    alias_sims_stmt = select(
        MaterialAliasORM.alias,
        func.word_similarity(MaterialAliasORM.alias, "cardboard").label("sim"),
    ).where(MaterialAliasORM.material_id == mat_a.value)
    alias_rows = db_session.execute(alias_sims_stmt).all()
    max_alias_sim = max(float(row[1]) for row in alias_rows)
    min_alias_sim = min(float(row[1]) for row in alias_rows)

    # MAX and MIN must differ so the test is meaningful
    assert max_alias_sim > min_alias_sim, (
        "alias similarities are indistinguishable -- test is vacuous"
    )
    # Reported score equals MAX
    assert abs(reported_sim - max_alias_sim) < 1e-6


@pytest.mark.integration
def test_search_empty_when_no_similarity_match(
    db_session: Session,
) -> None:
    """Query with zero trigram overlap against all aliases -> empty results.

    Verifies the HAVING MAX(similarity) > 0 filter: when no alias produces
    any trigram similarity to the query, the result list is empty.  Uses a
    deliberately nonsense query ("zzzzzzzqqqqq") that has zero pg_trgm
    similarity to all realistic material alias strings, so the test is
    correct whether or not seed data is present.
    """
    adapter = PgMaterialAliasSearch(db_session)
    results = adapter.search("zzzzzzzqqqqq")
    assert results == []


@pytest.mark.integration
def test_search_returns_material_ids_as_typed(
    db_session: Session,
) -> None:
    """Results carry MaterialId typed values, not raw UUIDs."""
    mat_a = _insert_material(db_session, "Glass")
    _insert_alias(db_session, mat_a, "glass")

    adapter = PgMaterialAliasSearch(db_session)
    results = adapter.search("glass")

    assert len(results) >= 1
    for mid, sim in results:
        assert isinstance(mid, MaterialId)
        assert isinstance(sim, float)


@pytest.mark.integration
def test_search_on_a_place_skips_materials_without_its_rules(
    db_session: Session,
) -> None:
    suffix = uuid.uuid4().hex[:8]
    place = make_jurisdiction(slug=f"denver-{suffix}")
    PgJurisdictionRepo(db_session).save(place)
    document = make_source_document(
        jurisdiction_id=place.id, url=f"https://example.gov/{suffix}"
    )
    PgSourceDocumentRepo(db_session).save(document)
    ruled = _insert_material(db_session, f"Cardboard {suffix}")
    unruled = _insert_material(db_session, f"Cardboard box {suffix}")
    _insert_alias(db_session, ruled, "cardboard")
    _insert_alias(db_session, unruled, "cardboard")
    PgRuleRepo(db_session).save(
        make_rule(
            jurisdiction_id=place.id,
            material_id=ruled,
            source_document_id=document.id,
        )
    )
    db_session.flush()

    results = PgMaterialAliasSearch(db_session).search("cardboard", place.id)

    assert [mid for mid, _ in results] == [ruled]
