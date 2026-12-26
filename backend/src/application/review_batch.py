"""ReviewBatch: the owner approves a batch, or rejects or approves its parts.

Approving a batch writes, in the caller's transaction, its materials and
parent links, each pending or failed rule not rejected with its source
and extraction record, each pending alias and its anchored catch-all
(D22, D33, D34). These use cases are the only ingestion code that
writes `rules`, `material_aliases`, `materials.parent_id` and
`catch_all_lines` (TR-10, INV-LLM-003). A rule the model linked to a
stored material is written on it, renamed to the proposed name with its
slug kept (D36, TR-14). Approval is checked for a second current rule on
any key -- place, material, qualifier (D43) and effective date -- before
anything is written (TR-09, INV-DATA-002). No regression suite gates it
(D19).
"""

import dataclasses
import logging
import uuid
from collections.abc import Iterable, Sequence
from datetime import date
from typing import Final

from src.domain.exceptions import ApprovalConflictError, EntityNotFoundError
from src.domain.ingestion.ingestion_repo import IngestionRepo
from src.domain.ingestion.material_match import slug_for, stored_material_for
from src.domain.ingestion.proposals import (
    AliasProposal,
    AliasProposalState,
    BatchOrigin,
    IngestionBatch,
    IngestionBatchId,
    ProposalState,
    ProposedStep,
    RuleProposal,
    RuleProposalState,
    material_links,
)
from src.domain.knowledge_base.catch_all import CatchAllLine
from src.domain.knowledge_base.catch_all_repo import CatchAllRepo
from src.domain.knowledge_base.jurisdiction import JurisdictionId
from src.domain.knowledge_base.material import (
    Material,
    MaterialAlias,
    MaterialCategory,
)
from src.domain.knowledge_base.material_repo import MaterialRepo
from src.domain.knowledge_base.rule import (
    Confidence,
    Rule,
    StepSource,
    qualifier_key,
)
from src.domain.knowledge_base.rule_repo import RuleRepo
from src.domain.knowledge_base.source import SourceDocument
from src.domain.knowledge_base.source_repo import SourceRepo
from src.domain.knowledge_base.taxonomy import kind_of
from src.domain.quote_normalize import states

logger = logging.getLogger(__name__)

_APPROVABLE: Final = (RuleProposalState.PENDING, RuleProposalState.FAILED)

# A material as approval finds it: a stored id, or the slug of a new one.
type _MaterialKey = tuple[str, str]
# A current rule's key within one place (INV-DATA-002, D43).
type _RuleKey = tuple[_MaterialKey, str | None, date | None]


def _placed(material: Material) -> Material:
    """The material with its place in the taxonomy, as its name gives it
    (D58). A category the owner set stays."""
    kind = kind_of(material.canonical_name)
    unset = material.category is MaterialCategory.OTHER
    return dataclasses.replace(
        material,
        form=kind.form,
        made_of=kind.made_of,
        category=kind.category if unset else material.category,
    )


class _Materials:
    """Each proposed material name, met with its stored material or made.

    A name a rule was linked by (D36) means that stored material; any
    other name meets a stored material by its own name or slug, or is
    made, once, as a new material.
    """

    _repo: MaterialRepo
    _stored: list[Material]
    _linked: dict[str, str]
    _made: dict[str, Material]

    def __init__(self, repo: MaterialRepo, rules: Iterable[RuleProposal]):
        self._repo = repo
        self._stored = repo.all_materials()
        self._linked = material_links(rules)
        self._made = {}

    def _find(self, name: str) -> Material | None:
        return stored_material_for(name, self._linked.get(name), self._stored)

    def key(self, name: str) -> _MaterialKey:
        found = self._find(name)
        if found is not None:
            return ("stored", str(found.id))
        return ("new", slug_for(name))

    def rename_linked(self) -> None:
        """Give each linked material its proposed name; its slug stays."""
        for name in self._linked:
            found = self._find(name)
            if found is not None and found.canonical_name != name:
                self._keep(dataclasses.replace(found, canonical_name=name))

    def get(self, name: str) -> Material:
        found = self._find(name)
        if found is not None:
            placed = _placed(found)
            if placed != found:
                self._keep(placed)
            return placed
        slug = slug_for(name)
        if slug not in self._made:
            made = _placed(
                Material(
                    id=self._repo.next_identity(),
                    canonical_name=name,
                    slug=slug,
                    category=MaterialCategory.OTHER,
                )
            )
            self._repo.save(made)
            self._made[slug] = made
            self._stored.append(made)
        return self._made[slug]

    def link(self, child: Material, parent: Material) -> None:
        self._keep(dataclasses.replace(child, parent_id=parent.id))

    def _keep(self, material: Material) -> None:
        self._repo.save(material)
        self._stored = [
            material if m.id == material.id else m for m in self._stored
        ]
        if material.slug in self._made:
            self._made[material.slug] = material


def _check_said(
    document: SourceDocument,
    rules: Iterable[RuleProposal],
    lines: Iterable[str] = (),
) -> None:
    """The page may have been read again since the batch was proposed, and
    no longer say what it quotes (INV-LLM-002)."""
    quotes = [*lines]
    for rule in rules:
        steps = (s.quote for s in rule.steps if s.source_url is None)
        quotes += [q for q in (rule.quote, *steps) if q is not None]
    for quote in quotes:
        if not states(document.source_text, quote):
            raise ApprovalConflictError(
                f"{document.url} no longer says {quote!r}; reject the rule or"
                + " read the page again"
            )


def _conflict(place: JurisdictionId, proposal: RuleProposal) -> str:
    day = proposal.effective_from
    when = day.isoformat() if day is not None else "no effective date"
    which = f" {proposal.qualifier!r}" if proposal.qualifier is not None else ""
    return (
        f"approving would leave two current rules in {place} for"
        + f" {proposal.material!r}{which} ({when})"
    )


def _check_conflicts(
    place: JurisdictionId,
    rules: Sequence[RuleProposal],
    current: Sequence[Rule],
    materials: _Materials,
) -> None:
    """Raise ApprovalConflictError if approval would leave two current
    rules on one (place, material, qualifier, effective date) (TR-09)."""
    current_ids = {r.id for r in current}
    replaced = [r.replaces_rule_id for r in rules if r.replaces_rule_id]
    for rule_id in replaced:
        if rule_id not in current_ids:
            raise ApprovalConflictError(
                f"rule {rule_id} a proposal replaces is no longer current"
            )
        if replaced.count(rule_id) > 1:
            raise ApprovalConflictError(f"two proposals replace rule {rule_id}")
    staying: set[_RuleKey] = {
        (
            ("stored", str(r.material_id)),
            qualifier_key(r.qualifier),
            r.effective_from,
        )
        for r in current
        if r.id not in replaced
    }
    seen: set[_RuleKey] = set()
    for proposal in rules:
        key = (
            materials.key(proposal.material),
            qualifier_key(proposal.qualifier),
            proposal.effective_from,
        )
        if key in seen or key in staying:
            raise ApprovalConflictError(_conflict(place, proposal))
        seen.add(key)


def _checked_analogies(
    batch: IngestionBatch, analogies: Iterable[uuid.UUID]
) -> frozenset[uuid.UUID]:
    """The ids, once each is known to name a pending alias of the batch."""
    pending = {
        a.id for a in batch.aliases if a.state is AliasProposalState.PENDING
    }
    marked = frozenset(analogies)
    unknown = sorted(str(alias_id) for alias_id in marked - pending)
    if unknown:
        raise EntityNotFoundError(
            "pending alias of the batch", ", ".join(unknown)
        )
    return marked


class ReviewBatch:
    _ingestion_repo: IngestionRepo
    _source_repo: SourceRepo
    _material_repo: MaterialRepo
    _rule_repo: RuleRepo
    _catch_all_repo: CatchAllRepo

    def __init__(
        self,
        *,
        ingestion_repo: IngestionRepo,
        source_repo: SourceRepo,
        material_repo: MaterialRepo,
        rule_repo: RuleRepo,
        catch_all_repo: CatchAllRepo,
    ) -> None:
        self._ingestion_repo = ingestion_repo
        self._source_repo = source_repo
        self._material_repo = material_repo
        self._rule_repo = rule_repo
        self._catch_all_repo = catch_all_repo

    def _batch(self, batch_id: IngestionBatchId) -> IngestionBatch:
        batch = self._ingestion_repo.find_batch_to_change(batch_id)
        if batch is None:
            raise EntityNotFoundError("IngestionBatch", str(batch_id))
        return batch

    def _source(self, batch: IngestionBatch) -> SourceDocument:
        registered = (
            self._ingestion_repo.find_registered_source(
                batch.registered_source_id
            )
            if batch.registered_source_id is not None
            else None
        )
        document = (
            self._source_repo.find_by_url(registered.url)
            if registered is not None
            else None
        )
        if document is None:
            raise EntityNotFoundError(
                "SourceDocument", f"the source of batch {batch.id}"
            )
        return document

    def approve(
        self,
        batch_id: IngestionBatchId,
        analogies: Iterable[uuid.UUID] = (),
    ) -> IngestionBatch:
        """`analogies` names pending aliases of the batch to write marked
        as analogies (D72); an id that names none refuses the approval
        before any write."""
        batch = self._batch(batch_id)
        approved = batch.approve()
        marked = _checked_analogies(batch, analogies)
        if batch.origin is BatchOrigin.DEMAND:
            return self._approve_demand(batch, approved, marked)
        document = self._source(batch)
        rules = [r for r in batch.rules if r.state in _APPROVABLE]
        lines = [
            c
            for c in batch.catch_alls
            if c.state is ProposalState.PENDING and c.quote is not None
        ]
        _check_said(document, rules, (line.quote or "" for line in lines))
        materials = self._checked_materials(document, rules)
        for parent in batch.parents:
            if parent.state is not ProposalState.PENDING:
                continue
            made = materials.get(parent.name)
            for child in parent.children:
                materials.link(materials.get(child), made)
        for proposal in rules:
            self._write_rule(proposal, document, materials)
        aliases = [
            a for a in batch.aliases if a.state is AliasProposalState.PENDING
        ]
        for alias in aliases:
            self._write_alias(alias, materials, analogy=alias.id in marked)
        for catch_all in lines:
            self._catch_all_repo.save(
                CatchAllLine(
                    id=catch_all.id,
                    source_document_id=document.id,
                    quote=catch_all.quote or "",
                    batch_id=batch.id.value,
                )
            )
        self._ingestion_repo.save_batch(approved)
        logger.info(
            "review_batch: approved batch=%s rules=%d replaced=%d"
            + " aliases=%d analogies=%d parents=%d catch_alls=%d",
            batch.id,
            len(rules),
            sum(r.replaces_rule_id is not None for r in rules),
            len(aliases),
            len(marked),
            sum(p.state is ProposalState.PENDING for p in batch.parents),
            len(lines),
        )
        return approved

    def _approve_demand(
        self,
        batch: IngestionBatch,
        approved: IngestionBatch,
        marked: frozenset[uuid.UUID],
    ) -> IngestionBatch:
        """A demand batch holds only aliases, each on a stored material,
        and has no source to write rules from (AC-96)."""
        materials = _Materials(self._material_repo, ())
        aliases = [
            a for a in batch.aliases if a.state is AliasProposalState.PENDING
        ]
        for alias in aliases:
            self._write_alias(alias, materials, analogy=alias.id in marked)
        self._ingestion_repo.save_batch(approved)
        logger.info(
            "review_batch: approved demand batch=%s aliases=%d analogies=%d",
            batch.id,
            len(aliases),
            len(marked),
        )
        return approved

    def approve_rule(
        self, batch_id: IngestionBatchId, rule_id: uuid.UUID
    ) -> IngestionBatch:
        """Make one pending or failed rule current by itself, written as
        batch approval writes it; the last one closes the batch (D22, D74,
        AC-81)."""
        batch = self._batch(batch_id)
        after = batch.approve_rule(rule_id)
        [proposal] = [r for r in batch.rules if r.id == rule_id]
        document = self._source(batch)
        _check_said(document, [proposal])
        materials = self._checked_materials(document, [proposal])
        self._write_rule(proposal, document, materials)
        self._ingestion_repo.save_batch(after)
        logger.info(
            "review_batch: batch=%s approved rule=%s alone replaced=%s",
            batch_id,
            rule_id,
            proposal.replaces_rule_id,
        )
        return after

    def _checked_materials(
        self, document: SourceDocument, rules: Sequence[RuleProposal]
    ) -> _Materials:
        """The rules' materials, once approving the rules is known to leave
        one current rule per key (TR-09); linked ones renamed (D36)."""
        place = document.jurisdiction_id
        materials = _Materials(self._material_repo, rules)
        _check_conflicts(
            place,
            rules,
            self._rule_repo.find_for_jurisdiction(place),
            materials,
        )
        materials.rename_linked()
        return materials

    def _write_rule(
        self,
        proposal: RuleProposal,
        document: SourceDocument,
        materials: _Materials,
    ) -> None:
        if proposal.quote is None:
            raise ApprovalConflictError(
                f"rule proposal {proposal.id} has no quote to write"
            )
        rule = Rule(
            id=self._rule_repo.next_identity(),
            jurisdiction_id=document.jurisdiction_id,
            material_id=materials.get(proposal.material).id,
            disposition=proposal.disposition,
            accepted_status=proposal.accepted_status,
            source_document_id=document.id,
            source_quote=proposal.quote,
            preparation_steps=tuple(s.words for s in proposal.steps),
            step_sources=tuple(
                StepSource(step.words, self._page(url, step, document).id)
                for step in proposal.steps
                if (url := step.source_url) is not None
            ),
            # A rule Jev kept rejecting is approved flagged (D22).
            confidence=(
                Confidence.LOW
                if proposal.state is RuleProposalState.FAILED
                else Confidence.HIGH
            ),
            effective_from=proposal.effective_from,
            qualifier=proposal.qualifier,
            extraction_id=proposal.id,
        )
        if proposal.replaces_rule_id is not None:
            self._rule_repo.replace(proposal.replaces_rule_id, rule)
        else:
            self._rule_repo.add(rule)

    def _page(
        self, url: str, step: ProposedStep, document: SourceDocument
    ) -> SourceDocument:
        """The place's other page the step is quoted from (D66); refused when
        that page, read again since, no longer says it (INV-LLM-002)."""
        page = self._source_repo.find_by_url(url)
        if page is None or page.jurisdiction_id != document.jurisdiction_id:
            raise EntityNotFoundError("SourceDocument", url)
        if not states(page.source_text, step.words):
            raise ApprovalConflictError(
                f"{url} no longer says {step.words!r}; reject the rule or"
                + " read its page again"
            )
        return page

    def _write_alias(
        self, alias: AliasProposal, materials: _Materials, *, analogy: bool
    ) -> None:
        self._material_repo.save_alias(
            MaterialAlias(
                material_id=materials.get(alias.material).id,
                alias=alias.alias,
                proposal_id=alias.id,
                analogy=analogy,
            )
        )

    def reject_rule(
        self, batch_id: IngestionBatchId, rule_id: uuid.UUID
    ) -> IngestionBatch:
        after = self._batch(batch_id).reject_rule(rule_id)
        self._ingestion_repo.save_batch(after)
        logger.info(
            "review_batch: batch=%s rejected rule=%s", batch_id, rule_id
        )
        return after

    def reject_alias(
        self, batch_id: IngestionBatchId, alias_id: uuid.UUID
    ) -> IngestionBatch:
        after = self._batch(batch_id).reject_alias(alias_id)
        self._ingestion_repo.save_batch(after)
        logger.info(
            "review_batch: batch=%s rejected alias=%s", batch_id, alias_id
        )
        return after

    def approve_alias(
        self,
        batch_id: IngestionBatchId,
        alias_id: uuid.UUID,
        *,
        analogy: bool = False,
    ) -> IngestionBatch:
        """Make an alias Jev rejected current by itself, once its batch is
        approved, so no material is made before its rules are (D33,
        AC-77)."""
        batch = self._batch(batch_id)
        after = batch.approve_alias(alias_id)
        [alias] = [a for a in batch.aliases if a.id == alias_id]
        self._write_alias(
            alias,
            _Materials(self._material_repo, batch.rules),
            analogy=analogy,
        )
        self._ingestion_repo.save_batch(after)
        logger.info(
            "review_batch: batch=%s approved alias=%s alone analogy=%s",
            batch_id,
            alias_id,
            analogy,
        )
        return after
