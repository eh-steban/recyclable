"""Migration 0008 round trip: retiring a rule and the correction batch."""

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


def _index_def(eng: Engine) -> str:
    with eng.connect() as conn:
        found = conn.execute(
            text(
                "SELECT indexdef FROM pg_indexes WHERE tablename = 'rules'"
                + " AND indexname = 'uq_rules_current_per_key'"
            )
        ).scalar_one()
    return str(found)


def _origin_check(eng: Engine) -> str:
    with eng.connect() as conn:
        found = conn.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
                + " WHERE conname = 'ck_ingestion_batches_origin'"
            )
        ).scalar_one()
    return str(found)


def _rule_columns(eng: Engine) -> set[str]:
    return {c["name"] for c in inspect(eng).get_columns("rules")}


@pytest.mark.integration
def test_upgrade_0008_adds_retiring_and_the_correction_origin(
    alembic_cfg: Config, engine: Engine
) -> None:
    command.downgrade(alembic_cfg, "0007_batch_approval")

    command.upgrade(alembic_cfg, "0008_rule_changes")

    assert "retired_at" in _rule_columns(engine)
    index_def = _index_def(engine)
    assert "superseded_by IS NULL" in index_def
    assert "retired_at IS NULL" in index_def
    assert "NULLS NOT DISTINCT" in index_def
    assert "correction" in _origin_check(engine)


@pytest.mark.integration
def test_downgrade_0008_restores_the_0007_index_and_origins(
    alembic_cfg: Config, engine: Engine
) -> None:
    command.upgrade(alembic_cfg, "0008_rule_changes")

    command.downgrade(alembic_cfg, "0007_batch_approval")

    assert "retired_at" not in _rule_columns(engine)
    index_def = _index_def(engine)
    assert "superseded_by IS NULL" in index_def
    assert "retired_at" not in index_def
    assert "correction" not in _origin_check(engine)
