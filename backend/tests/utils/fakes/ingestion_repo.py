"""In-memory implementation of IngestionRepo for tests."""

import uuid

from src.domain.ingestion.proposals import (
    BatchOrigin,
    BatchState,
    IngestionBatch,
    IngestionBatchId,
    RunState,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    RegisteredSourceId,
)


class MemIngestionRepo:
    def __init__(self) -> None:
        self.sources: dict[str, RegisteredSource] = {}
        self.batches: dict[uuid.UUID, IngestionBatch] = {}

    def next_registered_source_id(self) -> RegisteredSourceId:
        return RegisteredSourceId(uuid.uuid4())

    def save_registered_source(self, source: RegisteredSource, /) -> None:
        self.sources[source.url] = source

    def find_registered_source_by_url(
        self, url: str
    ) -> RegisteredSource | None:
        return self.sources.get(url)

    def find_registered_source(
        self, source_id: RegisteredSourceId
    ) -> RegisteredSource | None:
        return next(
            (s for s in self.sources.values() if s.id == source_id), None
        )

    def next_batch_id(self) -> IngestionBatchId:
        return IngestionBatchId(uuid.uuid4())

    def save_batch(self, batch: IngestionBatch, /) -> None:
        self.batches[batch.id.value] = batch

    def find_batch(self, batch_id: IngestionBatchId) -> IngestionBatch | None:
        return self.batches.get(batch_id.value)

    def find_batch_to_change(
        self, batch_id: IngestionBatchId
    ) -> IngestionBatch | None:
        return self.find_batch(batch_id)

    def find_batches(self) -> list[IngestionBatch]:
        return sorted(
            self.batches.values(), key=lambda b: b.started_at, reverse=True
        )

    def find_previous_batch(
        self, batch: IngestionBatch, /
    ) -> IngestionBatch | None:
        earlier = [
            b
            for b in self.find_batches()
            if batch.registered_source_id is not None
            and b.registered_source_id == batch.registered_source_id
            and b.origin is BatchOrigin.SOURCE
            and b.run_state is RunState.FINISHED
            and b.started_at < batch.started_at
        ]
        return earlier[0] if earlier else None

    def find_pending_batches(
        self, source_id: RegisteredSourceId
    ) -> list[IngestionBatch]:
        return [
            b
            for b in self.batches.values()
            if b.registered_source_id == source_id
            and b.state is BatchState.PENDING
        ]

    def find_sources_with_unfinished_runs(self) -> list[RegisteredSourceId]:
        return list(
            dict.fromkeys(
                b.registered_source_id
                for b in self.batches.values()
                if b.registered_source_id is not None and _unfinished(b)
            )
        )

    def find_unfinished_batches(
        self, source_id: RegisteredSourceId
    ) -> list[IngestionBatch]:
        return [
            b
            for b in self.batches.values()
            if b.registered_source_id == source_id and _unfinished(b)
        ]


def _unfinished(batch: IngestionBatch) -> bool:
    return batch.run_state in (RunState.RUNNING, RunState.WAITING)
