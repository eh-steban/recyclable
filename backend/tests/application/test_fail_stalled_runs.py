"""FailStalledRuns: a committed run no process holds is failed (D41)."""

import uuid
from datetime import UTC, datetime
from typing import final

from src.application.fail_stalled_runs import FailStalledRuns
from src.domain.ingestion.proposals import (
    BatchProposals,
    IngestionBatch,
    IngestionBatchId,
    RunState,
)
from src.domain.ingestion.registered_source import RegisteredSourceId
from tests.utils.fakes.ingestion_repo import MemIngestionRepo
from tests.utils.fakes.run_lock import FakeSourceRunLock

_STARTED = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
_NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


def _waiting() -> IngestionBatch:
    return IngestionBatch.start_from_source(
        id=IngestionBatchId(uuid.uuid4()),
        registered_source_id=RegisteredSourceId(uuid.uuid4()),
        model_id="claude-opus-5-5",
        prompt_version="extract_rules_v1",
        started_at=_STARTED,
    ).wait()


@final
class _Sweep:
    def __init__(self, *batches: IngestionBatch) -> None:
        self.repo = MemIngestionRepo()
        for batch in batches:
            self.repo.save_batch(batch)
        self.lock = FakeSourceRunLock()
        # The sources the lock held at each commit.
        self.commits: list[set[RegisteredSourceId]] = []

    def commit(self) -> None:
        self.commits.append(set(self.lock.holding))

    def run(self) -> list[IngestionBatch]:
        return FailStalledRuns(
            ingestion_repo=self.repo,
            run_lock=self.lock,
            commit=self.commit,
            clock=lambda: _NOW,
        ).execute()

    def stored(self, batch: IngestionBatch) -> IngestionBatch:
        found = self.repo.find_batch(batch.id)
        assert found is not None
        return found


def test_a_waiting_run_no_process_holds_is_failed() -> None:
    stalled = _waiting()
    sweep = _Sweep(stalled)

    [failed] = sweep.run()

    assert failed.id == stalled.id
    stored = sweep.stored(stalled)
    assert stored.run_state is RunState.FAILED
    assert stored.finished_at == _NOW


def test_a_resumed_run_no_process_holds_is_failed() -> None:
    stalled = _waiting().resume()
    sweep = _Sweep(stalled)

    [failed] = sweep.run()

    assert failed.id == stalled.id
    assert sweep.stored(stalled).run_state is RunState.FAILED


def test_a_run_whose_source_another_run_holds_is_left_alone() -> None:
    live = _waiting()
    stalled = _waiting()
    sweep = _Sweep(live, stalled)
    assert live.registered_source_id is not None
    sweep.lock.elsewhere.add(live.registered_source_id)

    [failed] = sweep.run()

    assert failed.id == stalled.id
    assert sweep.stored(live) == live


def test_the_failure_is_committed_while_the_source_is_held() -> None:
    stalled = _waiting()
    sweep = _Sweep(stalled)

    _ = sweep.run()

    assert sweep.commits == [{stalled.registered_source_id}]
    assert sweep.lock.holding == set()


def test_finished_and_failed_runs_are_left_alone() -> None:
    failed = _waiting().fail(_STARTED)
    finished = _waiting().resume().finish(BatchProposals(), _STARTED)
    sweep = _Sweep(failed, finished)

    assert sweep.run() == []
    assert sweep.stored(failed) == failed
    assert sweep.stored(finished) == finished
    assert sweep.lock.held == []
