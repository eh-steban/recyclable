"""A fake SourceRunLock: sources another process holds, and every hold."""

from collections.abc import Generator, Iterable
from contextlib import contextmanager
from typing import final

from src.domain.ingestion.registered_source import RegisteredSourceId
from src.domain.ingestion.run_lock import IngestionRunInProgressError


@final
class FakeSourceRunLock:
    def __init__(self, elsewhere: Iterable[RegisteredSourceId] = ()) -> None:
        self.elsewhere = set(elsewhere)
        self.holding: set[RegisteredSourceId] = set()
        self.held: list[RegisteredSourceId] = []

    @contextmanager
    def hold(self, source_id: RegisteredSourceId) -> Generator[None]:
        if source_id in self.elsewhere or source_id in self.holding:
            raise IngestionRunInProgressError(source_id)
        self.holding.add(source_id)
        self.held.append(source_id)
        try:
            yield
        finally:
            self.holding.discard(source_id)
