"""Meeting the current rules again when a source is read again.

A proposed rule on the same place, material, qualifier (D43) and
effective date as a current rule replaces it, unless that rule came from
an earlier approval and quotes the same passage: then nothing changed
and the proposal is left out (AC-65, AC-66). A curbside rule whose page is
now marked as a drop-off site's is proposed again all the same (D67). A
proposal that adds nothing to a rule another page still states is left out
too (D72). A hand-seeded rule, with no extraction record, is always
replaced, so every current rule gains one (TR-11, D15).

Differently named items do not share a stored material when that would
leave it two current rules on one key (INV-DATA-002): "office paper" and
"copy paper" are both paper, but each is written on its own material.
"""

import dataclasses
import logging
from collections.abc import Iterator, Sequence
from datetime import date

from src.domain.ingestion.material_match import slug_for, stored_material_for
from src.domain.ingestion.proposals import (
    BatchProposals,
    ProposedStep,
    RuleProposal,
    RuleProposalState,
    material_links,
)
from src.domain.knowledge_base.material import Material, MaterialId
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
    Disposition,
    Rule,
    qualifier_key,
)
from src.domain.knowledge_base.source import SourceDocument
from src.domain.quote_normalize import normalize, same_words, states

logger = logging.getLogger(__name__)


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


def _unchanged(proposal: RuleProposal, rule: Rule, *, drop_off: bool) -> bool:
    now_drop_off = (
        drop_off
        and proposal.disposition is Disposition.DROPOFF
        and rule.disposition is Disposition.CURBSIDE_RECYCLE
    )
    return (
        not now_drop_off
        and rule.extraction_id is not None
        and proposal.quote is not None
        and normalize(proposal.quote) == normalize(rule.source_quote)
    )


def _agrees(proposal: RuleProposal, rule: Rule) -> bool:
    """Whether they say to do the same; a line that does not say where an
    item goes contradicts no other."""
    return (
        proposal.accepted_status is rule.accepted_status
        and proposal.disposition in (rule.disposition, Disposition.UNKNOWN)
    )


def _adds_nothing(
    proposal: RuleProposal, rule: Rule, page: SourceDocument
) -> bool:
    """Whether a rule its own `page` still states says all the proposal
    does (D72)."""
    return (
        rule.extraction_id is not None
        and states(page.source_text, rule.source_quote)
        and proposal.state is not RuleProposalState.FAILED
        and proposal.accepted_status is not AcceptedStatus.CONDITIONAL
        and _agrees(proposal, rule)
        and all(
            any(same_words(step.words, said) for said in rule.preparation_steps)
            for step in proposal.steps
        )
    )


def keeping_borrowed_steps(
    proposals: BatchProposals,
    current: Sequence[Rule],
    waiting: Sequence[RuleProposal],
    pages: Sequence[SourceDocument],
    url: str,
) -> BatchProposals:
    """The proposals of the page at `url`, each with the steps borrowed from
    the place's other `pages` (D66), which reading this page does not state.
    One replacing another page's rule that says the same keeps that rule's
    steps too (D72).

    They come from the live rule a proposal replaces and from the rule of
    its name still `waiting` for review. A rule now rejected keeps none, nor
    is a step kept once its page no longer says it.
    """
    by_id = {rule.id: rule for rule in current}
    by_source = {page.id: page for page in pages}
    by_url = {page.url: page for page in pages if page.url != url}

    def borrowed(proposal: RuleProposal) -> Iterator[ProposedStep]:
        replaced = proposal.replaces_rule_id
        rule = None if replaced is None else by_id.get(replaced)
        for s in rule.step_sources if rule else ():
            if page := by_source.get(s.source_document_id):
                yield ProposedStep(s.step, s.step, source_url=page.url)
        if rule and _agrees(proposal, rule):
            page = by_source.get(rule.source_document_id)
            lent = {s.step for s in rule.step_sources}
            for step in rule.preparation_steps if page else ():
                if page and step not in lent:
                    yield ProposedStep(step, step, source_url=page.url)
        for other in waiting:
            if _name(other) == _name(proposal):
                yield from (s for s in other.steps if s.source_url)

    def kept(proposal: RuleProposal) -> RuleProposal:
        if proposal.accepted_status is AcceptedStatus.REJECTED:
            return proposal
        steps = list(proposal.steps)
        for step in borrowed(proposal):
            page = by_url.get(step.source_url or "")
            if page is None or not states(page.source_text, step.words):
                logger.warning(
                    "borrowed step not kept: material=%r page=%s",
                    proposal.material,
                    step.source_url,
                )
            elif not any(same_words(step.words, s.words) for s in steps):
                steps.append(step)
        return dataclasses.replace(proposal, steps=tuple(steps))

    return dataclasses.replace(
        proposals, rules=tuple(kept(rule) for rule in proposals.rules)
    )


def _name(rule: RuleProposal) -> tuple[str, str]:
    return rule.material.casefold(), (rule.qualifier or "").casefold()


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
    *,
    drop_off: bool = False,
    pages: Sequence[SourceDocument] = (),
    url: str = "",
) -> BatchProposals:
    """`current` is the place's current rules; `stored`, every material;
    `pages`, the place's stored pages, the one read again being at `url`.
    `drop_off`: the page is marked as a drop-off site's, so a rule still
    curbside has changed though its quote has not (D67)."""
    others = {page.id: page for page in pages if page.url != url}
    rules: list[RuleProposal] = []
    for proposal in without_shared_links(proposals.rules, stored):
        rule = _current_for(proposal, current, stored)
        if rule is None:
            rules.append(proposal)
            continue
        page = others.get(rule.source_document_id)
        if page is not None and _adds_nothing(proposal, rule, page):
            continue
        if page is not None and _agrees(proposal, rule):
            proposal = dataclasses.replace(
                proposal, disposition=rule.disposition
            )
        if not _unchanged(proposal, rule, drop_off=drop_off):
            rules.append(
                dataclasses.replace(proposal, replaces_rule_id=rule.id)
            )
    return dataclasses.replace(proposals, rules=tuple(rules))
