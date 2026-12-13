"""FailStalledRuns: fail each committed run whose process has gone (D41, D46).

The source is read and the failure committed while the sweep holds the
source's lock, so no run on it can start or finish in between.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from src.domain.ingestion.ingestion_repo import IngestionRepo
from src.domain.ingestion.proposals import IngestionBatch
from src.domain.ingestion.registered_source import RegisteredSourceId
from src.domain.ingestion.run_lock import (
    IngestionRunInProgressError,
    SourceRunLock,
)

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(tz=UTC)


class FailStalledRuns:
    _ingestion_repo: IngestionRepo
    _run_lock: SourceRunLock
    _commit: Callable[[], None]
    _clock: Callable[[], datetime]

    def __init__(
        self,
        *,
        ingestion_repo: IngestionRepo,
        run_lock: SourceRunLock,
        commit: Callable[[], None],
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._ingestion_repo = ingestion_repo
        self._run_lock = run_lock
        self._commit = commit
        self._clock = clock

    def execute(self) -> list[IngestionBatch]:
        failed: list[IngestionBatch] = []
        sources = self._ingestion_repo.find_sources_with_unfinished_runs()
        for source_id in sources:
            try:
                with self._run_lock.hold(source_id):
                    failed.extend(self._fail_source(source_id))
                    self._commit()
            except IngestionRunInProgressError:
                continue
        return failed

    def _fail_source(
        self, source_id: RegisteredSourceId
    ) -> list[IngestionBatch]:
        now = self._clock()
        failed: list[IngestionBatch] = []
        for batch in self._ingestion_repo.find_unfinished_batches(source_id):
            stalled = batch.fail(now)
            self._ingestion_repo.save_batch(stalled)
            logger.warning(
                "fail_stalled_runs: failed batch=%s run_state=%s",
                batch.id,
                batch.run_state,
            )
            failed.append(stalled)
        return failed
