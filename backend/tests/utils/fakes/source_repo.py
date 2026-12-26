"""In-memory implementation of SourceRepo for tests."""

import uuid
from typing import override

from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.source import (
    SourceDocument,
    SourceId,
    SourceTextVersion,
)
from tests.utils.fakes._base import InMemoryRepo


class MemSourceRepo(InMemoryRepo[SourceDocument, SourceId]):
    def __init__(self) -> None:
        super().__init__()
        self._versions: list[SourceTextVersion] = []

    @override
    def next_identity(self) -> SourceId:
        return SourceId(uuid.uuid4())

    def find_for_jurisdiction(
        self, jurisdiction_id: JurisdictionId
    ) -> list[SourceDocument]:
        return [
            s
            for s in self._store.values()
            if s.jurisdiction_id == jurisdiction_id
        ]

    def find_by_url(self, url: str) -> SourceDocument | None:
        return next((s for s in self._store.values() if s.url == url), None)

    def save_text_version(self, version: SourceTextVersion, /) -> None:
        if not any(
            (v.source_document_id, v.source_text_hash)
            == (version.source_document_id, version.source_text_hash)
            for v in self._versions
        ):
            self._versions.append(version)

    def find_text_versions(
        self, source_id: SourceId
    ) -> list[SourceTextVersion]:
        return sorted(
            (v for v in self._versions if v.source_document_id == source_id),
            key=lambda v: v.fetched_at,
        )
