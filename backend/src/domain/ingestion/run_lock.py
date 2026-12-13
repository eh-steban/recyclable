"""SourceRunLock port: at most one ingestion run per source (D46)."""

from contextlib import AbstractContextManager
from typing import Protocol

from src.domain.exceptions import DomainError
from src.domain.ingestion.registered_source import RegisteredSourceId


class IngestionRunInProgressError(DomainError):
    """Another run holds the source; this one is refused before it starts."""

    source_id: RegisteredSourceId

    def __init__(self, source_id: RegisteredSourceId) -> None:
        self.source_id = source_id
        super().__init__(
            f"an ingestion run on registered source {source_id.value} is"
            + " already in progress"
        )


class SourceRunLock(Protocol):
    def hold(
        self, source_id: RegisteredSourceId
    ) -> AbstractContextManager[None]:
        """Hold the source for the block, in every process.

        Raises IngestionRunInProgressError at once, without waiting, if
        another run holds it.
        """
        ...
