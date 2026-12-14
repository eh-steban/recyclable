"""Migration 0010 round trip: the discovery candidates table."""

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


def _has_table(eng: Engine) -> bool:
    return inspect(eng).has_table("discovery_candidates")


@pytest.mark.integration
def test_upgrade_0010_adds_discovery_candidates(
    alembic_cfg: Config, engine: Engine
) -> None:
    command.downgrade(alembic_cfg, "0009_place_parents")

    command.upgrade(alembic_cfg, "0010_discovery_candidates")

    assert _has_table(engine)
    unique = inspect(engine).get_unique_constraints("discovery_candidates")
    assert sorted(c["column_names"] for c in unique) == [
        ["jurisdiction_id", "url"],
        ["seq"],
    ]


@pytest.mark.integration
def test_downgrade_0010_drops_discovery_candidates(
    alembic_cfg: Config, engine: Engine
) -> None:
    command.upgrade(alembic_cfg, "0010_discovery_candidates")

    command.downgrade(alembic_cfg, "0009_place_parents")

    assert not _has_table(engine)
