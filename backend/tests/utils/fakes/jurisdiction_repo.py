"""In-memory implementation of JurisdictionRepo for tests."""

import uuid
from typing import override

from src.domain.knowledge_base.jurisdiction import Jurisdiction, JurisdictionId
from tests.utils.fakes._base import InMemoryRepo


class MemJurisdictionRepo(InMemoryRepo[Jurisdiction, JurisdictionId]):
    @override
    def next_identity(self) -> JurisdictionId:
        return JurisdictionId(uuid.uuid4())

    def find_by_slug(self, slug: str) -> Jurisdiction | None:
        return next((j for j in self._store.values() if j.slug == slug), None)

    def find_layers(self, slug: str) -> list[Jurisdiction]:
        layers: list[Jurisdiction] = []
        place = self.find_by_slug(slug)
        while place is not None and place not in layers:
            layers.append(place)
            parent_id = place.parent_id
            place = None if parent_id is None else self.find_by_id(parent_id)
        return layers
