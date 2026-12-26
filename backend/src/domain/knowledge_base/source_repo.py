"""SourceRepo port (Protocol)."""

from typing import Protocol

from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.source import (
    SourceDocument,
    SourceId,
    SourceTextVersion,
)
from src.domain.shared.repo import Repo


class SourceRepo(Repo[SourceDocument, SourceId], Protocol):
    def find_for_jurisdiction(
        self, jurisdiction_id: JurisdictionId
    ) -> list[SourceDocument]: ...

    def find_by_url(self, url: str) -> SourceDocument | None: ...

    def save_text_version(self, version: SourceTextVersion, /) -> None:
        """Keep a text the document held; a text already kept is a no-op."""
        ...

    def find_text_versions(
        self, source_id: SourceId
    ) -> list[SourceTextVersion]:
        """The texts kept for the document, oldest reading first."""
        ...
