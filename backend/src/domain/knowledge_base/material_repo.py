"""MaterialRepo port (Protocol)."""

from collections.abc import Collection
from typing import Protocol

from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.material import (
    Material,
    MaterialAlias,
    MaterialId,
)
from src.domain.shared.repo import Repo


class MaterialRepo(Repo[Material, MaterialId], Protocol):
    def find_by_slug(self, slug: str) -> Material | None: ...

    def find_aliases_for(
        self, material_id: MaterialId
    ) -> list[MaterialAlias]: ...

    def all_materials(self) -> list[Material]: ...

    def find_by_name(self, text: str) -> list[Material]:
        """Every material whose canonical name or an alias equals `text`,
        case and spacing ignored."""
        ...

    def find_with_current_rule(self) -> list[Material]:
        """The materials at least one current rule is about."""
        ...

    def find_on_place(self, place_id: JurisdictionId) -> list[Material]:
        """The materials a current rule on the place is about, and their
        parents (INV-AUTH-002)."""
        ...

    def find_aliases_of(
        self, material_ids: Collection[MaterialId]
    ) -> list[MaterialAlias]:
        """Every alias of the given materials."""
        ...

    def save_alias(self, alias: MaterialAlias) -> None:
        """Store the alias; an alias the material already has is kept,
        taking the alias's proposal only when it had none, and the
        alias's analogy mark (TR-15)."""
        ...
