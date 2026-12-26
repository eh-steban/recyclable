"""Migration 0012 round trip: the analogy mark on a material alias (D72)."""

import os
import uuid
from collections.abc import Generator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, inspect, text

BACKEND_DIR = os.path.join(os.path.dirname(__file__), "..", "..")

_BEFORE = "0011_place_help_link"
_AFTER = "0012_analogy_alias_mark"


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


@pytest.fixture()
def at_0011(alembic_cfg: Config, engine: Engine) -> Generator[Engine]:
    """The schema at 0011, emptied of the alias each test stores."""
    command.downgrade(alembic_cfg, _BEFORE)
    yield engine
    with engine.begin() as conn:
        _ = conn.execute(text("DELETE FROM material_aliases"))
        _ = conn.execute(
            text("DELETE FROM materials WHERE slug = 'pizza-box-0012'")
        )


def _analogy_column(eng: Engine) -> dict[str, object] | None:
    columns = inspect(eng).get_columns("material_aliases")
    return next((dict(c) for c in columns if c["name"] == "analogy"), None)


@pytest.mark.integration
def test_alias_stored_before_reads_unmarked_after(
    alembic_cfg: Config, at_0011: Engine
) -> None:
    material_id = uuid.uuid4()
    with at_0011.begin() as conn:
        _ = conn.execute(
            text(
                "INSERT INTO materials (id, canonical_name, slug, category)"
                + " VALUES (:id, 'pizza box', 'pizza-box-0012', 'paper')"
            ),
            {"id": material_id},
        )
        _ = conn.execute(
            text(
                "INSERT INTO material_aliases (id, material_id, alias)"
                + " VALUES (:id, :material, 'soiled gift box')"
            ),
            {"id": uuid.uuid4(), "material": material_id},
        )

    command.upgrade(alembic_cfg, _AFTER)

    with at_0011.connect() as conn:
        marked = conn.execute(
            text(
                "SELECT analogy FROM material_aliases"
                + " WHERE alias = 'soiled gift box'"
            )
        ).scalar_one()
    assert marked is False
    column = _analogy_column(at_0011)
    assert column is not None
    assert column["nullable"] is False


@pytest.mark.integration
def test_downgrade_drops_the_analogy_mark(
    alembic_cfg: Config, at_0011: Engine
) -> None:
    command.upgrade(alembic_cfg, _AFTER)

    command.downgrade(alembic_cfg, _BEFORE)

    assert _analogy_column(at_0011) is None
