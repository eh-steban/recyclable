"""IngestionRepo port: registered sources and their batches."""

from typing import Protocol

from src.domain.ingestion.proposals import IngestionBatch, IngestionBatchId
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    RegisteredSourceId,
)


class IngestionRepo(Protocol):
    def next_registered_source_id(self) -> RegisteredSourceId: ...

    def save_registered_source(self, source: RegisteredSource, /) -> None:
        """Insert, or update the row with the same id.

        A second source at an address already registered raises
        DuplicateAggregateError: one address, one registered source.
        """
        ...

    def find_registered_source_by_url(
        self, url: str
    ) -> RegisteredSource | None: ...

    def find_registered_source(
        self, source_id: RegisteredSourceId
    ) -> RegisteredSource | None: ...

    def next_batch_id(self) -> IngestionBatchId: ...

    def save_batch(self, batch: IngestionBatch, /) -> None:
        """Insert, or update the batch and its proposals by their ids."""
        ...

    def find_batch(
        self, batch_id: IngestionBatchId
    ) -> IngestionBatch | None: ...

    def find_batch_to_change(
        self, batch_id: IngestionBatchId
    ) -> IngestionBatch | None:
        """The batch, held until the transaction ends: a second change to
        it waits, then reads what the first one saved."""
        ...

    def find_batches(self) -> list[IngestionBatch]:
        """Every batch, the latest run first."""
        ...

    def find_previous_batch(
        self, batch: IngestionBatch, /
    ) -> IngestionBatch | None:
        """The latest finished run on the same source started before
        `batch`; never a correction, which holds one rule."""
        ...

    def find_pending_batches(
        self, source_id: RegisteredSourceId
    ) -> list[IngestionBatch]:
        """The source's batches waiting for review, held like
        `find_batch_to_change`: one approved meanwhile is not among them."""
        ...

    def find_sources_with_unfinished_runs(self) -> list[RegisteredSourceId]:
        """Each source with a batch whose run is waiting or running."""
        ...

    def find_unfinished_batches(
        self, source_id: RegisteredSourceId
    ) -> list[IngestionBatch]:
        """The source's batches whose run is waiting or running."""
        ...
