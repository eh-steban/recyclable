"""Meeting the current rules again when a source is read again.

A proposed rule on the same place, material, qualifier (D43) and
effective date as a current rule replaces it, unless that rule came from
an earlier approval and quotes the same passage: then nothing changed
and the proposal is left out (AC-65, AC-66). A hand-seeded rule, with no
extraction record, is always replaced, so every current rule gains one
(TR-11, D15).
"""

import dataclasses
from collections.abc import Sequence

from src.domain.ingestion.material_match import stored_material_for
from src.domain.ingestion.proposals import BatchProposals, RuleProposal
from src.domain.knowledge_base.material import Material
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


def against_current_rules(
    proposals: BatchProposals,
    current: Sequence[Rule],
    stored: Sequence[Material],
) -> BatchProposals:
    """`current` is the place's current rules; `stored`, every material."""
    rules: list[RuleProposal] = []
    for proposal in proposals.rules:
        rule = _current_for(proposal, current, stored)
        if rule is None:
            rules.append(proposal)
        elif not _unchanged(proposal, rule):
            rules.append(
                dataclasses.replace(proposal, replaces_rule_id=rule.id)
            )
    return dataclasses.replace(proposals, rules=tuple(rules))
