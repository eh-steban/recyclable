"""PgSourceRunLock: one run per source, across connections and processes."""

import uuid

import pytest
from sqlalchemy import Engine

from src.domain.ingestion.registered_source import RegisteredSourceId
from src.domain.ingestion.run_lock import IngestionRunInProgressError
from src.infra.db.source_run_lock import PgSourceRunLock


def _source() -> RegisteredSourceId:
    return RegisteredSourceId(uuid.uuid4())


class _Crash(Exception):
    pass


@pytest.mark.integration
def test_a_held_source_refuses_a_second_hold(db_engine: Engine) -> None:
    source = _source()

    with (
        PgSourceRunLock(db_engine).hold(source),
        pytest.raises(IngestionRunInProgressError) as raised,
        PgSourceRunLock(db_engine).hold(source),
    ):
        pass

    assert raised.value.source_id == source


@pytest.mark.integration
def test_a_source_is_free_again_once_its_hold_ends(db_engine: Engine) -> None:
    source = _source()
    lock = PgSourceRunLock(db_engine)

    with lock.hold(source):
        pass

    with lock.hold(source):
        pass


@pytest.mark.integration
def test_a_hold_that_raises_lets_go_of_its_source(db_engine: Engine) -> None:
    source = _source()
    lock = PgSourceRunLock(db_engine)

    with pytest.raises(_Crash), lock.hold(source):
        raise _Crash

    with lock.hold(source):
        pass


@pytest.mark.integration
def test_holding_one_source_leaves_another_free(db_engine: Engine) -> None:
    lock = PgSourceRunLock(db_engine)

    with lock.hold(_source()), lock.hold(_source()):
        pass
