"""PgSourceRunLock: the SourceRunLock port over a Postgres advisory lock.

Each hold takes a session-level advisory lock on its own connection,
kept outside any transaction so a day-long run waiting on Jev is never
idle in a transaction. Postgres frees the lock when that connection
closes, so a killed run lets go of its source with its process.
"""

import logging
from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import Boolean, Engine, func, select

from src.domain.ingestion.registered_source import RegisteredSourceId
from src.domain.ingestion.run_lock import IngestionRunInProgressError

logger = logging.getLogger(__name__)


def _key(source_id: RegisteredSourceId) -> int:
    return int.from_bytes(source_id.value.bytes[:8], "big", signed=True)


class PgSourceRunLock:
    _engine: Engine

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    @contextmanager
    def hold(self, source_id: RegisteredSourceId) -> Generator[None]:
        key = _key(source_id)
        with self._engine.connect() as connection:
            autocommit = connection.execution_options(
                isolation_level="AUTOCOMMIT"
            )
            taken = autocommit.execute(
                select(func.pg_try_advisory_lock(key, type_=Boolean))
            ).scalar_one()
            if not taken:
                logger.warning(
                    "source_run_lock: refused source=%s, another run holds it",
                    source_id.value,
                )
                raise IngestionRunInProgressError(source_id)
            try:
                yield
            finally:
                _ = autocommit.execute(select(func.pg_advisory_unlock(key)))
