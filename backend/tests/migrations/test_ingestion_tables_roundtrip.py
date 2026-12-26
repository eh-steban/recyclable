"""Migration 0005 round trip: ingestion tables and the source-address index.

Upgrading to 0005 creates the registered-source, batch and proposal
tables and the unique index on source_documents.url; downgrading to 0004
removes them (INV-OPS-003).
"""

import contextlib
import os
from collections.abc import Generator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, inspect

BACKEND_DIR = os.path.join(os.path.dirname(__file__), "..", "..")

_TABLES = {
    "registered_sources",
    "ingestion_batches",
    "rule_proposals",
    "alias_proposals",
    "parent_material_proposals",
    "catch_all_proposals",
}
_URL_INDEX = "uq_source_documents_url"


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


def _tables(eng: Engine) -> set[str]:
    return set(inspect(eng).get_table_names())


def _source_indexes(eng: Engine) -> set[str]:
    return {
        str(index["name"])
        for index in inspect(eng).get_indexes("source_documents")
    }


@pytest.mark.integration
def test_upgrade_0005_creates_the_ingestion_tables(
    alembic_cfg: Config, engine: Engine
) -> None:
    with contextlib.suppress(Exception):
        command.downgrade(alembic_cfg, "0004_pg_trgm_index")

    command.upgrade(alembic_cfg, "0005_ingestion_batches")

    assert _tables(engine) >= _TABLES
    assert _URL_INDEX in _source_indexes(engine)


@pytest.mark.integration
def test_downgrade_0005_removes_them(
    alembic_cfg: Config, engine: Engine
) -> None:
    command.upgrade(alembic_cfg, "0005_ingestion_batches")

    command.downgrade(alembic_cfg, "0004_pg_trgm_index")

    assert not (_TABLES & _tables(engine))
    assert _URL_INDEX not in _source_indexes(engine)
    assert "source_documents" in _tables(engine)
