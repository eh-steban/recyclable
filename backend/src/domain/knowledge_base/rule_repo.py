"""RuleRepo port (Protocol).

find_for() implements exact-tuple match for INV-PROD-002:
no cross-jurisdiction fallback, no cross-material fallback.
"""

from datetime import datetime
from typing import Protocol

from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.material import MaterialId
from src.domain.knowledge_base.rule import Rule, RuleId
from src.domain.shared.repo import Repo


class RuleRepo(Repo[Rule, RuleId], Protocol):
    def add(self, rule: Rule) -> None:
        """Store a new current rule.

        Raises DuplicateAggregateError, writing nothing, when a current rule
        already holds its place, material, qualifier and effective date
        (INV-DATA-002).
        """
        ...

    def replace(self, old_id: RuleId, new_rule: Rule) -> None:
        """Mark the current rule `old_id` replaced by `new_rule`, then
        store `new_rule`; the old rule's content is kept (INV-DATA-001,
        INV-AUTH-002).

        Raises RuleNotCurrentError, writing nothing, when `old_id` is
        missing or not current.
        """
        ...

    def retire(self, rule_id: RuleId, at: datetime) -> None:
        """Mark the current rule retired at `at`; it is kept, and no longer
        current (INV-AUTH-002).

        Raises RuleNotCurrentError, writing nothing, when `rule_id` is
        missing or not current.
        """
        ...

    def find_current(self) -> list[Rule]:
        """Every current rule, of every place (INV-AUTH-002)."""
        ...

    def qualifier_words(self) -> frozenset[str]:
        """The lowercased whole words of every current rule's `qualifier`
        (D71, INV-AUTH-002), as `words_of` reads them."""
        ...

    def current_fingerprint(self) -> str:
        """A digest of everything a lookup answer reads: the current rules,
        the materials, their aliases, the catch-all lines, the sources and
        the places. It changes whenever any of them does (TR-20, D26)."""
        ...

    def find_for(
        self,
        jurisdiction_id: JurisdictionId,
        material_id: MaterialId,
    ) -> list[Rule]:
        """Return current rules for an exact (jurisdiction, material) tuple.

        Returns only current rules: not replaced, not retired
        (INV-AUTH-002).
        """
        ...

    def find_all_for(
        self,
        jurisdiction_id: JurisdictionId,
        material_id: MaterialId,
    ) -> list[Rule]:
        """Every current rule on the exact (jurisdiction, material) tuple,
        of every qualifier, newest `effective_from` first (INV-AUTH-002,
        INV-PROD-002)."""
        ...

    def find_for_jurisdiction(
        self, jurisdiction_id: JurisdictionId
    ) -> list[Rule]:
        """Return all current rules for a jurisdiction.

        Returns only current rules: not replaced, not retired
        (INV-AUTH-002).
        Used by SEO page use cases to enumerate the active material set
        for a jurisdiction without iterating over all materials.
        """
        ...
