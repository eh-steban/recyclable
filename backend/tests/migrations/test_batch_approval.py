"""Migration 0007 round trip: the schema batch approval writes into.

Upgrading adds the extraction record on rules, the catch-all lines, the
source text versions and an alias's proposal; it rebuilds the current
rule index on (place, material, qualifier, effective date) with NULLS NOT
DISTINCT, the qualifier telling apart two lines on one material (D43),
and defers the `superseded_by` key. Downgrading restores the old index
and an immediate key (INV-DATA-002, INV-OPS-003).
"""

import os
from collections.abc import Generator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, inspect, text

BACKEND_DIR = os.path.join(os.path.dirname(__file__), "..", "..")


@pytest.fixture(scope="module")
def alembic_cfg(db_url: str) -> Config:
    cfg = Config(os.path.join(BACKEND_DIR, "alembic.ini"))
    cfg.set_main_option(
        "script_location", os.path.join(BACKEND_DIR, "migrations")
    )
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture(scope="module")
def engine(db_url: str, alembic_cfg: Config) -> Generator[Engine]:
    # lock_timeout so blocked DDL fails fast instead of hanging the suite.
    eng = create_engine(
        db_url, connect_args={"options": "-c lock_timeout=5000"}
    )
    yield eng
    command.upgrade(alembic_cfg, "head")
    eng.dispose()


def _index_def(eng: Engine, name: str) -> str | None:
    with eng.connect() as conn:
        found = conn.execute(
            text(
                "SELECT indexdef FROM pg_indexes WHERE tablename = 'rules'"
                + " AND indexname = :name"
            ),
            {"name": name},
        ).scalar_one_or_none()
    return None if found is None else str(found)


def _superseded_by_deferred(eng: Engine) -> tuple[bool, bool]:
    with eng.connect() as conn:
        row = conn.execute(
            text(
                "SELECT condeferrable, condeferred FROM pg_constraint"
                + " WHERE conname = 'fk_rules_superseded_by'"
            )
        ).one()
    return bool(row[0]), bool(row[1])


def _tables(eng: Engine) -> set[str]:
    return set(inspect(eng).get_table_names())


@pytest.mark.integration
def test_upgrade_0007_rebuilds_the_index_and_defers_the_key(
    alembic_cfg: Config, engine: Engine
) -> None:
    command.downgrade(alembic_cfg, "0006_run_waiting_state")

    command.upgrade(alembic_cfg, "0007_batch_approval")

    index_def = _index_def(engine, "uq_rules_current_per_key")
    assert index_def is not None
    assert (
        "(jurisdiction_id, material_id, qualifier, effective_from)" in index_def
    )
    assert "NULLS NOT DISTINCT" in index_def
    assert "superseded_by IS NULL" in index_def
    assert _index_def(engine, "uq_rules_active_per_jurisdiction_material") is (
        None
    )
    assert _superseded_by_deferred(engine) == (True, True)
    assert {"catch_all_lines", "source_text_versions"} <= _tables(engine)
    rule_columns = {c["name"] for c in inspect(engine).get_columns("rules")}
    alias_columns = {
        c["name"] for c in inspect(engine).get_columns("material_aliases")
    }
    assert {"extraction_id", "qualifier"} <= rule_columns
    assert "alias_proposal_id" in alias_columns


@pytest.mark.integration
def test_downgrade_0007_restores_the_old_index_and_an_immediate_key(
    alembic_cfg: Config, engine: Engine
) -> None:
    command.upgrade(alembic_cfg, "0007_batch_approval")

    command.downgrade(alembic_cfg, "0006_run_waiting_state")

    index_def = _index_def(engine, "uq_rules_active_per_jurisdiction_material")
    assert index_def is not None
    assert "(jurisdiction_id, material_id)" in index_def
    assert _index_def(engine, "uq_rules_current_per_key") is None
    assert _superseded_by_deferred(engine) == (False, False)
    assert not {"catch_all_lines", "source_text_versions"} & _tables(engine)
    rule_columns = {c["name"] for c in inspect(engine).get_columns("rules")}
    assert not {"extraction_id", "qualifier"} & rule_columns
