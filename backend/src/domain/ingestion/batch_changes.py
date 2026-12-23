"""What a batch proposes that its source's previous batch did not.

The owner reads what changed instead of every rule again, so any doubt
counts as a change: a rule is unchanged only when everything approval
would write reads the same.
"""

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from src.domain.ingestion.proposals import (
    AliasProposal,
    AliasProposalState,
    IngestionBatch,
    RuleProposal,
    RuleProposalState,
    material_links,
)
from src.domain.knowledge_base.taxonomy import singular
from src.domain.knowledge_base.words import words_of

# How much of two names must be shared for rules quoting different
# passages to be one rule reworded.
_SAME_NAME: Final = 0.5


class RuleDifference(StrEnum):
    NAME = "name"
    ANSWER = "answer"
    EFFECTIVE_FROM = "effective_from"
    STEPS = "steps"
    QUOTE = "quote"
    # Failed now, and not in the previous batch.
    FLAGGED = "flagged"
    # The stored material it is written on.
    LINK = "link"
    # The current rule it takes the place of.
    REPLACES = "replaces"
    # The owner rejected it in the previous batch.
    REJECTED_BEFORE = "rejected_before"
    # Approved in the previous batch and proposed again, which happens only
    # when the current rule was since retired or corrected.
    APPROVED_BEFORE = "approved_before"


@dataclass(frozen=True, slots=True)
class RuleChange:
    """`previous` is None for a rule the previous batch did not have."""

    previous: RuleProposal | None
    differences: tuple[RuleDifference, ...] = ()


@dataclass(frozen=True, slots=True)
class BatchChanges:
    previous: IngestionBatch
    # By proposal id; an unchanged proposal is in neither.
    rules: Mapping[uuid.UUID, RuleChange]
    aliases: frozenset[uuid.UUID]
    # The previous batch's undecided or rejected rules this one has no
    # counterpart for. An approved one is left out of a new batch while its
    # rule still stands, so its absence says nothing.
    gone: tuple[RuleProposal, ...]

    @classmethod
    def between(
        cls,
        previous: IngestionBatch,
        batch: IngestionBatch,
        analogies: Iterable[str] = (),
    ) -> BatchChanges:
        """`analogies` are the stored aliases marked as analogies: writing
        one again unmarked clears its mark, so each is always read."""
        pairs = _paired(batch.rules, previous.rules)
        links, links_before = _links(batch), _links(previous)
        changes = {
            rule.id: change
            for i, rule in enumerate(batch.rules)
            if (change := _change(rule, pairs.get(i), links, links_before))
            is not None
        }
        kept = {rule.id for rule in pairs.values()}
        known = {_alias_key(a) for a in previous.aliases if _undecided(a)}
        marked = {_text(a) for a in analogies}
        return cls(
            previous=previous,
            rules=changes,
            aliases=frozenset(
                a.id
                for a in batch.aliases
                if _alias_key(a) not in known
                or _text(a.alias) in marked
                or links.get(a.material) != links_before.get(a.material)
            ),
            gone=tuple(
                r
                for r in previous.rules
                if r.id not in kept
                and r.state is not RuleProposalState.APPROVED
            ),
        )


def _links(batch: IngestionBatch) -> dict[str, str]:
    """The links approval follows, or followed: a rejected rule's is not."""
    return material_links(
        r for r in batch.rules if r.state is not RuleProposalState.REJECTED
    )


def _change(
    rule: RuleProposal,
    previous: RuleProposal | None,
    links: Mapping[str, str],
    links_before: Mapping[str, str],
) -> RuleChange | None:
    if previous is None:
        return RuleChange(previous=None)
    differs = {
        RuleDifference.NAME: _name(rule) != _name(previous),
        RuleDifference.ANSWER: _answer(rule) != _answer(previous),
        RuleDifference.EFFECTIVE_FROM: (
            rule.effective_from != previous.effective_from
        ),
        RuleDifference.STEPS: _steps(rule) != _steps(previous),
        RuleDifference.QUOTE: _text(rule.quote) != _text(previous.quote),
        RuleDifference.FLAGGED: (
            rule.state is RuleProposalState.FAILED
            and previous.state is not RuleProposalState.FAILED
        ),
        RuleDifference.LINK: (
            links.get(rule.material) != links_before.get(previous.material)
        ),
        RuleDifference.REPLACES: (
            rule.replaces_rule_id != previous.replaces_rule_id
        ),
        RuleDifference.REJECTED_BEFORE: (
            previous.state is RuleProposalState.REJECTED
        ),
        RuleDifference.APPROVED_BEFORE: (
            previous.state is RuleProposalState.APPROVED
        ),
    }
    found = tuple(d for d, differ in differs.items() if differ)
    return RuleChange(previous=previous, differences=found) if found else None


def _paired(
    rules: Sequence[RuleProposal], previous: Sequence[RuleProposal]
) -> dict[int, RuleProposal]:
    """Each rule's counterpart by position, one to one, the closest first."""
    scored = sorted(
        (
            (score, i, j)
            for i, rule in enumerate(rules)
            for j, before in enumerate(previous)
            if (score := _likeness(rule, before)) is not None
        ),
        key=lambda s: ([-part for part in s[0]], s[1], s[2]),
    )
    pairs: dict[int, RuleProposal] = {}
    taken: set[int] = set()
    for _, i, j in scored:
        if i not in pairs and j not in taken:
            pairs[i] = previous[j]
            taken.add(j)
    return pairs


def _likeness(
    rule: RuleProposal, before: RuleProposal
) -> tuple[float, ...] | None:
    """How alike two rules are, the most telling part first; None when
    they are not one rule."""
    mine, theirs = _name_words(rule), _name_words(before)
    shared = len(mine & theirs) / (len(mine | theirs) or 1)
    same_quote = _text(rule.quote) == _text(before.quote)
    if shared == 0 or (shared < _SAME_NAME and not same_quote):
        return None
    return (
        shared,
        _name(rule) == _name(before),
        same_quote,
        _answer(rule) == _answer(before),
        _steps(rule) == _steps(before),
    )


def _text(text: str | None) -> str:
    return " ".join((text or "").split()).casefold()


def _name(rule: RuleProposal) -> tuple[str, str]:
    return _text(rule.material), _text(rule.qualifier)


def _name_words(rule: RuleProposal) -> frozenset[str]:
    words = words_of(f"{rule.material} {rule.qualifier or ''}")
    return frozenset(singular(w) for w in words)


def _answer(rule: RuleProposal) -> tuple[str, str]:
    return rule.accepted_status, rule.disposition


def _steps(rule: RuleProposal) -> tuple[str, ...]:
    # The words approval writes: the page's, or the model's without them.
    return tuple(_text(s.quote or s.stated_support) for s in rule.steps)


def _alias_key(alias: AliasProposal) -> tuple[str, str, bool]:
    # The material as written: a link is found by the exact name.
    return (
        _text(alias.alias),
        alias.material,
        alias.state is AliasProposalState.JEV_REJECTED,
    )


def _undecided(alias: AliasProposal) -> bool:
    return alias.state in (
        AliasProposalState.PENDING,
        AliasProposalState.JEV_REJECTED,
    )
