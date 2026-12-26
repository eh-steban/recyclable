"""Migration 0011 round trip: every place's help link (D59, D63)."""

import os
import uuid
from collections.abc import Generator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, inspect, text

BACKEND_DIR = os.path.join(os.path.dirname(__file__), "..", "..")

_BEFORE = "0010_discovery_candidates"
_AFTER = "0011_place_help_link"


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
def at_0010(alembic_cfg: Config, engine: Engine) -> Generator[Engine]:
    """The schema at 0010, emptied of the places each test stores."""
    command.downgrade(alembic_cfg, _BEFORE)
    yield engine
    with engine.begin() as conn:
        _ = conn.execute(text("DELETE FROM source_documents"))
        _ = conn.execute(text("DELETE FROM registered_sources"))
        _ = conn.execute(text("DELETE FROM jurisdictions"))


def _place(conn: Connection, slug: str) -> uuid.UUID:
    place_id = uuid.uuid4()
    _ = conn.execute(
        text(
            "INSERT INTO jurisdictions (id, name, slug, type, country,"
            + " supported_status) VALUES (:id, :slug, :slug, 'city', 'US',"
            + " 'supported')"
        ),
        {"id": place_id, "slug": slug},
    )
    return place_id


def _document(
    conn: Connection,
    place_id: uuid.UUID,
    url: str,
    authority_level: int,
    fetched_at: str,
) -> None:
    _ = conn.execute(
        text(
            "INSERT INTO source_documents (id, jurisdiction_id, url, title,"
            + " authority_level, fetched_at, source_text, source_text_hash)"
            + " VALUES (:id, :place, :url, 'Guide', :level, :fetched,"
            + " 'text', 'hash')"
        ),
        {
            "id": uuid.uuid4(),
            "place": place_id,
            "url": url,
            "level": authority_level,
            "fetched": fetched_at,
        },
    )


def _registered(conn: Connection, place_id: uuid.UUID, url: str) -> None:
    _ = conn.execute(
        text(
            "INSERT INTO registered_sources (id, url, jurisdiction_id, layer,"
            + " region) VALUES (:id, :url, :place, 'local', 'Denver')"
        ),
        {"id": uuid.uuid4(), "url": url, "place": place_id},
    )


def _help_url(conn: Connection, slug: str) -> str:
    return conn.execute(
        text("SELECT help_url FROM jurisdictions WHERE slug = :slug"),
        {"slug": slug},
    ).scalar_one()


def _help_column(eng: Engine) -> dict[str, object] | None:
    columns = inspect(eng).get_columns("jurisdictions")
    return next((dict(c) for c in columns if c["name"] == "help_url"), None)


@pytest.mark.integration
def test_upgrade_sets_the_most_authoritative_document_url(
    alembic_cfg: Config, at_0010: Engine
) -> None:
    with at_0010.begin() as conn:
        denver = _place(conn, "denver-co-us")
        _document(conn, denver, "https://blog.example/denver", 4, "2026-01-01")
        _document(conn, denver, "https://denvergov.org/a", 1, "2026-03-01")
        _document(conn, denver, "https://denvergov.org/b", 1, "2026-02-01")
        _registered(conn, denver, "https://denvergov.org/registered")

    command.upgrade(alembic_cfg, _AFTER)

    with at_0010.connect() as conn:
        assert _help_url(conn, "denver-co-us") == "https://denvergov.org/b"
    column = _help_column(at_0010)
    assert column is not None
    assert column["nullable"] is False


@pytest.mark.integration
def test_upgrade_falls_back_to_the_registered_source_url(
    alembic_cfg: Config, at_0010: Engine
) -> None:
    with at_0010.begin() as conn:
        colorado = _place(conn, "colorado-us")
        _registered(conn, colorado, "https://cdphe.colorado.gov/list")

    command.upgrade(alembic_cfg, _AFTER)

    with at_0010.connect() as conn:
        assert _help_url(conn, "colorado-us") == (
            "https://cdphe.colorado.gov/list"
        )


@pytest.mark.integration
def test_upgrade_refuses_a_place_with_no_source_and_names_it(
    alembic_cfg: Config, at_0010: Engine
) -> None:
    with at_0010.begin() as conn:
        _ = _place(conn, "boulder-co-us")

    with pytest.raises(Exception, match="boulder-co-us"):
        command.upgrade(alembic_cfg, _AFTER)

    assert _help_column(at_0010) is None


@pytest.mark.integration
def test_downgrade_drops_the_help_link(
    alembic_cfg: Config, at_0010: Engine
) -> None:
    command.upgrade(alembic_cfg, _AFTER)

    command.downgrade(alembic_cfg, _BEFORE)

    assert _help_column(at_0010) is None
