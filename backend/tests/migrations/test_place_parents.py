"""Migration 0009 round trip: a place's parent."""

import os
from collections.abc import Generator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, inspect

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


def _parent_column(eng: Engine) -> dict[str, object] | None:
    columns = inspect(eng).get_columns("jurisdictions")
    return next((dict(c) for c in columns if c["name"] == "parent_id"), None)


def _parent_foreign_keys(eng: Engine) -> list[str]:
    return [
        fk["referred_table"]
        for fk in inspect(eng).get_foreign_keys("jurisdictions")
        if fk["constrained_columns"] == ["parent_id"]
    ]


@pytest.mark.integration
def test_upgrade_0009_adds_a_nullable_parent_on_jurisdictions(
    alembic_cfg: Config, engine: Engine
) -> None:
    command.downgrade(alembic_cfg, "0008_rule_changes")

    command.upgrade(alembic_cfg, "0009_place_parents")

    column = _parent_column(engine)
    assert column is not None
    assert column["nullable"] is True
    assert _parent_foreign_keys(engine) == ["jurisdictions"]


@pytest.mark.integration
def test_downgrade_0009_drops_the_parent(
    alembic_cfg: Config, engine: Engine
) -> None:
    command.upgrade(alembic_cfg, "0009_place_parents")

    command.downgrade(alembic_cfg, "0008_rule_changes")

    assert _parent_column(engine) is None
    assert _parent_foreign_keys(engine) == []
