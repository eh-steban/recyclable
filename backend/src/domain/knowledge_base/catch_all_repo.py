"""CatchAllRepo port: each source's current catch-all line."""

from typing import Protocol

from src.domain.knowledge_base.catch_all import CatchAllLine
from src.domain.knowledge_base.source import SourceId


class CatchAllRepo(Protocol):
    def save(self, line: CatchAllLine, /) -> None:
        """Make the line its source's current one, in place of any other."""
        ...

    def find_for_source(self, source_id: SourceId) -> CatchAllLine | None: ...

    def find_all(self) -> list[CatchAllLine]: ...
