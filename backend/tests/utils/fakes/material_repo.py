"""In-memory implementation of MaterialRepo for tests."""

import dataclasses
import uuid
from collections.abc import Collection
from typing import override

from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.material import (
    Material,
    MaterialAlias,
    MaterialId,
)
from tests.utils.fakes._base import InMemoryRepo
from tests.utils.fakes.rule_repo import MemRuleRepo


def _name_key(text: str) -> str:
    return " ".join(text.casefold().split())


class MemMaterialRepo(InMemoryRepo[Material, MaterialId]):
    """`rules`, when given, is what `find_with_current_rule` and
    `find_on_place` read."""

    def __init__(self, rules: MemRuleRepo | None = None) -> None:
        super().__init__()
        self._aliases: list[MaterialAlias] = []
        self._rules: MemRuleRepo | None = rules

    @override
    def next_identity(self) -> MaterialId:
        return MaterialId(uuid.uuid4())

    def add_alias(self, alias: MaterialAlias) -> None:
        self._aliases.append(alias)

    def save_alias(self, alias: MaterialAlias) -> None:
        for i, stored in enumerate(self._aliases):
            if (stored.material_id, stored.alias) == (
                alias.material_id,
                alias.alias,
            ):
                self._aliases[i] = dataclasses.replace(
                    stored,
                    proposal_id=stored.proposal_id or alias.proposal_id,
                    analogy=alias.analogy,
                )
                return
        self._aliases.append(alias)

    def find_by_slug(self, slug: str) -> Material | None:
        return next((m for m in self._store.values() if m.slug == slug), None)

    def find_aliases_for(self, material_id: MaterialId) -> list[MaterialAlias]:
        return [a for a in self._aliases if a.material_id == material_id]

    def all_materials(self) -> list[Material]:
        return list(self._store.values())

    def find_by_name(self, text: str) -> list[Material]:
        key = _name_key(text)
        aliased = {
            a.material_id for a in self._aliases if _name_key(a.alias) == key
        }
        return [
            m
            for m in self._store.values()
            if _name_key(m.canonical_name) == key or m.id in aliased
        ]

    def find_with_current_rule(self) -> list[Material]:
        if self._rules is None:
            return []
        ruled = {r.material_id for r in self._rules.find_current()}
        return [m for m in self._store.values() if m.id in ruled]

    def find_on_place(self, place_id: JurisdictionId) -> list[Material]:
        if self._rules is None:
            return []
        ruled = {
            r.material_id for r in self._rules.find_for_jurisdiction(place_id)
        }
        parents = {
            m.parent_id
            for m in self._store.values()
            if m.id in ruled and m.parent_id is not None
        }
        return [m for m in self._store.values() if m.id in ruled | parents]

    def find_aliases_of(
        self, material_ids: Collection[MaterialId]
    ) -> list[MaterialAlias]:
        wanted = set(material_ids)
        return [a for a in self._aliases if a.material_id in wanted]
