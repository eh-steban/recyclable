"""Migration 0006 round trip: a run may be saved as waiting on Jev.

Upgrading to 0006 lets `ingestion_batches.run_state` be `waiting`;
downgrading to 0005 restores the old check, failing any run still
waiting first, so the downgrade never meets a row it forbids
(INV-OPS-003).
"""

import contextlib
import os
import uuid
from collections.abc import Generator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, inspect, text

BACKEND_DIR = os.path.join(os.path.dirname(__file__), "..", "..")
_CHECK = "ck_ingestion_batches_run_state"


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


def _run_state_check(eng: Engine) -> str:
    [check] = [
        c
        for c in inspect(eng).get_check_constraints("ingestion_batches")
        if c["name"] == _CHECK
    ]
    return str(check["sqltext"])


def _insert_batch(eng: Engine, run_state: str) -> uuid.UUID:
    batch_id = uuid.uuid4()
    with eng.begin() as conn:
        _ = conn.execute(
            text(
                "INSERT INTO ingestion_batches (id, origin, model_id,"
                + " prompt_version, state, run_state, started_at)"
                + " VALUES (:id, 'demand', 'claude-opus-5-5',"
                + " 'extract_rules_v1', 'pending', :run_state, now())"
            ),
            {"id": batch_id, "run_state": run_state},
        )
    return batch_id


def _run_state(eng: Engine, batch_id: uuid.UUID) -> str:
    with eng.connect() as conn:
        return str(
            conn.execute(
                text("SELECT run_state FROM ingestion_batches WHERE id = :id"),
                {"id": batch_id},
            ).scalar_one()
        )


def _delete_batch(eng: Engine, batch_id: uuid.UUID) -> None:
    with eng.begin() as conn:
        _ = conn.execute(
            text("DELETE FROM ingestion_batches WHERE id = :id"),
            {"id": batch_id},
        )


@pytest.mark.integration
def test_upgrade_0006_lets_a_run_wait(
    alembic_cfg: Config, engine: Engine
) -> None:
    with contextlib.suppress(Exception):
        command.downgrade(alembic_cfg, "0005_ingestion_batches")

    command.upgrade(alembic_cfg, "0006_run_waiting_state")

    assert "waiting" in _run_state_check(engine)
    batch_id = _insert_batch(engine, "waiting")
    assert _run_state(engine, batch_id) == "waiting"
    _delete_batch(engine, batch_id)


@pytest.mark.integration
def test_downgrade_0006_fails_waiting_runs_and_restores_the_check(
    alembic_cfg: Config, engine: Engine
) -> None:
    command.upgrade(alembic_cfg, "0006_run_waiting_state")
    batch_id = _insert_batch(engine, "waiting")

    command.downgrade(alembic_cfg, "0005_ingestion_batches")

    assert "waiting" not in _run_state_check(engine)
    assert _run_state(engine, batch_id) == "failed"
    _delete_batch(engine, batch_id)
