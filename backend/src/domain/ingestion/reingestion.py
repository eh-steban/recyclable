"""Meeting the current rules again when a source is read again.

A proposed rule on the same place, material, qualifier (D43) and
effective date as a current rule replaces it, unless that rule came from
an earlier approval and quotes the same passage: then nothing changed
and the proposal is left out (AC-65, AC-66). A hand-seeded rule, with no
extraction record, is always replaced, so every current rule gains one
(TR-11, D15).

Differently named items do not share a stored material when that would
leave it two current rules on one key (INV-DATA-002): "office paper" and
"copy paper" are both paper, but each is written on its own material.
"""

import dataclasses
from collections.abc import Sequence
from datetime import date

from src.domain.ingestion.material_match import slug_for, stored_material_for
from src.domain.ingestion.proposals import (
    BatchProposals,
    RuleProposal,
    material_links,
)
from src.domain.knowledge_base.material import Material, MaterialId
from src.domain.knowledge_base.rule import Rule, qualifier_key
from src.domain.quote_normalize import normalize


def _current_for(
    proposal: RuleProposal,
    current: Sequence[Rule],
    stored: Sequence[Material],
) -> Rule | None:
    material = stored_material_for(
        proposal.material, proposal.material_slug, stored
    )
    if material is None:
        return None
    return next(
        (
            rule
            for rule in current
            if rule.material_id == material.id
            and qualifier_key(rule.qualifier)
            == qualifier_key(proposal.qualifier)
            and rule.effective_from == proposal.effective_from
        ),
        None,
    )


def _unchanged(proposal: RuleProposal, rule: Rule) -> bool:
    return (
        rule.extraction_id is not None
        and proposal.quote is not None
        and normalize(proposal.quote) == normalize(rule.source_quote)
    )


def without_shared_links(
    rules: Sequence[RuleProposal], stored: Sequence[Material]
) -> tuple[RuleProposal, ...]:
    """The rules with the links removed that put differently named items
    on one key; a name that is the stored material's own still meets it."""
    kept = tuple(rules)
    # A name that loses its link can meet another material by name, and
    # clash there; each pass removes a link, so this ends.
    while clashing := _clashing_names(kept, stored):
        kept = tuple(
            dataclasses.replace(rule, material_slug=None)
            if rule.material in clashing
            else rule
            for rule in kept
        )
    return kept


def _clashing_names(
    rules: Sequence[RuleProposal], stored: Sequence[Material]
) -> set[str]:
    """The linked names that share a stored material, qualifier and
    effective date with another name."""
    links = material_links(rules)
    names: dict[tuple[MaterialId, str | None, date | None], set[str]] = {}
    for rule in rules:
        met = stored_material_for(
            rule.material, links.get(rule.material), stored
        )
        if met is not None:
            key = (met.id, qualifier_key(rule.qualifier), rule.effective_from)
            names.setdefault(key, set()).add(rule.material)
    return {
        name
        for sharing in names.values()
        if len({slug_for(n) for n in sharing}) > 1
        for name in sharing
        if name in links
    }


def against_current_rules(
    proposals: BatchProposals,
    current: Sequence[Rule],
    stored: Sequence[Material],
) -> BatchProposals:
    """`current` is the place's current rules; `stored`, every material."""
    rules: list[RuleProposal] = []
    for proposal in without_shared_links(proposals.rules, stored):
        rule = _current_for(proposal, current, stored)
        if rule is None:
            rules.append(proposal)
        elif not _unchanged(proposal, rule):
            rules.append(
                dataclasses.replace(proposal, replaces_rule_id=rule.id)
            )
    return dataclasses.replace(proposals, rules=tuple(rules))
