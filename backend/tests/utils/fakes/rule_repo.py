"""In-memory implementation of RuleRepo for tests."""

import dataclasses
import uuid
from datetime import datetime
from typing import override

from src.domain.exceptions import DuplicateAggregateError, RuleNotCurrentError
from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.material import MaterialId
from src.domain.knowledge_base.rule import Rule, RuleId
from src.domain.knowledge_base.words import words_of
from tests.utils.fakes._base import InMemoryRepo


def _current(rule: Rule) -> bool:
    return rule.superseded_by is None and rule.retired_at is None


def _key(rule: Rule) -> tuple[object, ...]:
    return (
        rule.jurisdiction_id,
        rule.material_id,
        rule.qualifier,
        rule.effective_from,
    )


class MemRuleRepo(InMemoryRepo[Rule, RuleId]):
    @override
    def next_identity(self) -> RuleId:
        return RuleId(uuid.uuid4())

    def add(self, rule: Rule) -> None:
        if any(_key(r) == _key(rule) for r in self.find_current()):
            raise DuplicateAggregateError("Rule", str(rule.id))
        self._store[rule.id.value] = rule

    def replace(self, old_id: RuleId, new_rule: Rule) -> None:
        old = self._store.get(old_id.value)
        if old is None or not _current(old):
            raise RuleNotCurrentError(str(old_id))
        self._store[old_id.value] = dataclasses.replace(
            old, superseded_by=new_rule.id
        )
        self._store[new_rule.id.value] = new_rule

    def retire(self, rule_id: RuleId, at: datetime) -> None:
        rule = self._store.get(rule_id.value)
        if rule is None or not _current(rule):
            raise RuleNotCurrentError(str(rule_id))
        self._store[rule_id.value] = dataclasses.replace(rule, retired_at=at)

    def find_current(self) -> list[Rule]:
        return [r for r in self._store.values() if _current(r)]

    def qualifier_words(self) -> frozenset[str]:
        return frozenset(
            word
            for r in self.find_current()
            if r.qualifier is not None
            for word in words_of(r.qualifier)
        )

    def current_fingerprint(self) -> str:
        """The current rules alone: this fake holds no other records."""
        return repr(sorted(map(repr, self.find_current())))

    def find_for_jurisdiction(
        self, jurisdiction_id: JurisdictionId
    ) -> list[Rule]:
        return [
            r
            for r in self._store.values()
            if r.jurisdiction_id == jurisdiction_id and _current(r)
        ]

    def find_all_for(
        self,
        jurisdiction_id: JurisdictionId,
        material_id: MaterialId,
    ) -> list[Rule]:
        return self.find_for(jurisdiction_id, material_id)

    def find_for(
        self,
        jurisdiction_id: JurisdictionId,
        material_id: MaterialId,
    ) -> list[Rule]:
        # The real repo applies LIMIT 1; the fake returns all matches
        # (sorted effective_from DESC, None last) so tests can assert
        # uniqueness.
        active = [
            r
            for r in self._store.values()
            if (
                r.jurisdiction_id == jurisdiction_id
                and r.material_id == material_id
                and _current(r)
            )
        ]
        return sorted(
            active,
            key=lambda r: (
                r.effective_from is None,
                -(r.effective_from.toordinal() if r.effective_from else 0),
            ),
        )
