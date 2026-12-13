"""In-memory implementation of CatchAllRepo for tests."""

from src.domain.knowledge_base.catch_all import CatchAllLine
from src.domain.knowledge_base.source import SourceId


class MemCatchAllRepo:
    def __init__(self) -> None:
        self.lines: dict[SourceId, CatchAllLine] = {}

    def save(self, line: CatchAllLine, /) -> None:
        self.lines[line.source_document_id] = line

    def find_for_source(self, source_id: SourceId) -> CatchAllLine | None:
        return self.lines.get(source_id)

    def find_all(self) -> list[CatchAllLine]:
        return list(self.lines.values())
