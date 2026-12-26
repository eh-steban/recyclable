"""Migration 0013 round trip: the unserved-request log (D66)."""

import os
from collections.abc import Generator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, inspect

BACKEND_DIR = os.path.join(os.path.dirname(__file__), "..", "..")

_BEFORE = "0012_analogy_alias_mark"
_AFTER = "0013_unserved_requests"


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


@pytest.mark.integration
def test_upgrade_creates_the_log_with_no_identity_column(
    alembic_cfg: Config, engine: Engine
) -> None:
    command.downgrade(alembic_cfg, _BEFORE)

    command.upgrade(alembic_cfg, _AFTER)

    columns = inspect(engine).get_columns("unserved_requests")
    assert {c["name"] for c in columns} == {
        "id",
        "item",
        "location",
        "reason",
        "requested_at",
    }


@pytest.mark.integration
def test_downgrade_drops_the_log(alembic_cfg: Config, engine: Engine) -> None:
    command.upgrade(alembic_cfg, _AFTER)

    command.downgrade(alembic_cfg, _BEFORE)

    assert not inspect(engine).has_table("unserved_requests")
