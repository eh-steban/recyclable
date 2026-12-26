"""A fake UnservedSearchLog holding fixed misses."""

from typing import final

from src.domain.ingestion.unserved_search_log import UnservedSearch


@final
class FakeUnservedSearchLog:
    def __init__(self, misses: list[UnservedSearch]) -> None:
        self._misses = list(misses)

    def misses(self) -> list[UnservedSearch]:
        return list(self._misses)
