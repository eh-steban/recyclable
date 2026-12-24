"""IngestionBatch aggregate: one run's proposals, each with its own state.

Each rule, alias, parent-material and catch-all proposal keeps its own
state (D21, D27, D33). INV-LLM-003: proposals are never rules; only
approval makes a rule current. INV-OPS-002: a run that extracts retires
the source's pending batch; a failed run leaves it pending. A rule close
to no passage of its source is dropped: kept with the run, outside its
rules, so approval never reads it (D21).
"""

import dataclasses
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Final, Protocol, Self, override

from src.domain.exceptions import DomainError, EntityNotFoundError
from src.domain.ingestion.extraction_llm import (
    ExtractedRule,
    Extraction,
    StepKind,
)
from src.domain.ingestion.jev import JevRead
from src.domain.ingestion.registered_source import RegisteredSourceId
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition, RuleId

# The prompt version a correction batch records: no prompt made it.
CORRECTION_PROMPT_VERSION: Final = "owner_correction"
# What a demand batch the owner proposed with the alias command records
# in place of a model and its prompt (D73).
OWNER_MODEL_ID: Final = "owner"
OWNER_ALIAS_PROMPT_VERSION: Final = "owner_alias"


class BatchOrigin(StrEnum):
    SOURCE = "source"
    DEMAND = "demand"
    # One rule the owner corrected, on the source of the rule it replaces.
    CORRECTION = "correction"


class BatchState(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    # A later run on the same source took its place before approval.
    RETIRED = "retired"


class RunState(StrEnum):
    RUNNING = "running"
    # Jev is unreachable; the run sleeps and tries again (D5, D41).
    WAITING = "waiting"
    FINISHED = "finished"
    FAILED = "failed"


class RuleProposalState(StrEnum):
    PENDING = "pending"
    FAILED = "failed"
    DROPPED = "dropped"
    REJECTED = "rejected"
    APPROVED = "approved"


class AliasProposalState(StrEnum):
    PENDING = "pending"
    JEV_REJECTED = "jev_rejected"
    REJECTED = "rejected"
    APPROVED = "approved"


class ProposalState(StrEnum):
    """The states of a parent-material or catch-all proposal."""

    PENDING = "pending"
    REJECTED = "rejected"
    APPROVED = "approved"


class BatchStateError(DomainError):
    """A batch transition its current state does not allow."""


class BatchWrongStateError(BatchStateError):
    """A review step the batch's state does not allow."""


class RuleNotPendingError(DomainError):
    """A review step on a rule proposal the owner already decided."""


class AliasNotRejectedError(DomainError):
    """Approving alone an alias Jev did not reject (D33)."""


@dataclass(frozen=True, slots=True)
class ProposedStep:
    stated_support: str
    # The source passage anchoring finds for the step; None until then.
    quote: str | None = None
    kind: StepKind = StepKind.PREPARE
    # The page it is quoted from, when not the rule's own (D66).
    source_url: str | None = None

    @property
    def words(self) -> str:
        """The words approval writes: the page's, or the model's without
        them."""
        return self.quote or self.stated_support


@dataclass(frozen=True, slots=True)
class RuleProposal:
    material: str
    source_wording: str
    stated_support: str
    accepted_status: AcceptedStatus
    disposition: Disposition
    steps: tuple[ProposedStep, ...] = ()
    effective_from: date | None = None
    qualifier: str | None = None
    # The source passage anchoring finds for the rule, or its item's own part
    # of a list; None until then.
    quote: str | None = None
    state: RuleProposalState = RuleProposalState.PENDING
    jev_read: JevRead | None = None
    jev_failures: int = 0
    replaces_rule_id: RuleId | None = None
    # The stored material the model linked the rule to (D36), if any.
    material_slug: str | None = None
    id: uuid.UUID = field(default_factory=uuid.uuid4)

    @classmethod
    def from_extracted(cls, rule: ExtractedRule) -> Self:
        return cls(
            material=rule.material,
            material_slug=rule.material_slug,
            source_wording=rule.source_wording,
            stated_support=rule.stated_support,
            accepted_status=rule.accepted_status,
            disposition=rule.disposition,
            steps=tuple(ProposedStep(step) for step in rule.steps),
            effective_from=rule.effective_from,
            qualifier=rule.qualifier,
        )


def material_links(rules: Iterable[RuleProposal]) -> dict[str, str]:
    """The stored material's slug each proposed name is written on (D36).

    One rule's link holds for every rule and alias with that name.
    """
    return {
        r.material: r.material_slug
        for r in rules
        if r.material_slug is not None
    }


@dataclass(frozen=True, slots=True)
class AliasProposal:
    material: str
    alias: str
    reason: str
    state: AliasProposalState = AliasProposalState.PENDING
    jev_read: JevRead | None = None
    id: uuid.UUID = field(default_factory=uuid.uuid4)


@dataclass(frozen=True, slots=True)
class ParentMaterialProposal:
    name: str
    children: tuple[str, ...]
    state: ProposalState = ProposalState.PENDING
    id: uuid.UUID = field(default_factory=uuid.uuid4)


@dataclass(frozen=True, slots=True)
class CatchAllProposal:
    stated_support: str
    quote: str | None = None
    state: ProposalState = ProposalState.PENDING
    id: uuid.UUID = field(default_factory=uuid.uuid4)


def _at_drop_off(rule: RuleProposal) -> RuleProposal:
    if rule.disposition is not Disposition.CURBSIDE_RECYCLE:
        return rule
    return dataclasses.replace(rule, disposition=Disposition.DROPOFF)


@dataclass(frozen=True, slots=True)
class BatchProposals:
    """What a run proposes, before or after verification."""

    rules: tuple[RuleProposal, ...] = ()
    dropped: tuple[RuleProposal, ...] = ()
    aliases: tuple[AliasProposal, ...] = ()
    parents: tuple[ParentMaterialProposal, ...] = ()
    catch_alls: tuple[CatchAllProposal, ...] = ()

    def at_drop_off(self) -> Self:
        """The proposals of a drop-off site's page: what it takes for
        recycling is taken there, not left at the curb (D67)."""
        return dataclasses.replace(
            self,
            rules=tuple(_at_drop_off(r) for r in self.rules),
            dropped=tuple(_at_drop_off(r) for r in self.dropped),
        )

    @classmethod
    def from_extraction(cls, extraction: Extraction) -> Self:
        catch_alls = (
            (CatchAllProposal(extraction.catch_all),)
            if extraction.catch_all is not None
            else ()
        )
        return cls(
            rules=tuple(
                RuleProposal.from_extracted(rule) for rule in extraction.rules
            ),
            aliases=tuple(
                AliasProposal(a.material, a.alias, a.reason)
                for a in extraction.aliases
            ),
            parents=tuple(
                ParentMaterialProposal(p.name, p.children)
                for p in extraction.parents
            ),
            catch_alls=catch_alls,
        )


@dataclass(frozen=True, slots=True)
class IngestionBatchId:
    value: uuid.UUID

    @override
    def __str__(self) -> str:
        return str(self.value)


@dataclass(frozen=True, slots=True)
class IngestionBatch:
    """One run on a registered source (origin `source`) or on demand.

    `state` is the review state; `run_state` is how the run went. A run
    that failed holds no proposals.
    """

    id: IngestionBatchId
    origin: BatchOrigin
    registered_source_id: RegisteredSourceId | None
    model_id: str
    prompt_version: str
    started_at: datetime
    state: BatchState = BatchState.PENDING
    run_state: RunState = RunState.RUNNING
    finished_at: datetime | None = None
    rules: tuple[RuleProposal, ...] = ()
    dropped: tuple[RuleProposal, ...] = ()
    aliases: tuple[AliasProposal, ...] = ()
    parents: tuple[ParentMaterialProposal, ...] = ()
    catch_alls: tuple[CatchAllProposal, ...] = ()

    def __post_init__(self) -> None:
        from_source = self.origin is not BatchOrigin.DEMAND
        if from_source != (self.registered_source_id is not None):
            raise ValueError(
                "a batch names its registered source exactly when its"
                + f" origin is not demand; origin={self.origin}"
            )

    @classmethod
    def start_from_source(
        cls,
        *,
        id: IngestionBatchId,
        registered_source_id: RegisteredSourceId,
        model_id: str,
        prompt_version: str,
        started_at: datetime,
    ) -> Self:
        return cls(
            id=id,
            origin=BatchOrigin.SOURCE,
            registered_source_id=registered_source_id,
            model_id=model_id,
            prompt_version=prompt_version,
            started_at=started_at,
        )

    @classmethod
    def from_demand(
        cls,
        *,
        id: IngestionBatchId,
        aliases: tuple[AliasProposal, ...],
        model_id: str,
        prompt_version: str,
        at: datetime,
    ) -> Self:
        """A finished batch of aliases with no source: proposed from
        searches that found nothing (`ProposeDemandAliases`, AC-96), or
        one alias the owner proposed (`ProposeOwnerAlias`, D73)."""
        return cls(
            id=id,
            origin=BatchOrigin.DEMAND,
            registered_source_id=None,
            model_id=model_id,
            prompt_version=prompt_version,
            started_at=at,
            run_state=RunState.FINISHED,
            finished_at=at,
            aliases=aliases,
        )

    @classmethod
    def correction(
        cls,
        *,
        id: IngestionBatchId,
        registered_source_id: RegisteredSourceId,
        rule: RuleProposal,
        model_id: str,
        at: datetime,
    ) -> Self:
        """A finished batch holding one rule the owner corrected (D22).

        `model_id` is Jev's: no extraction model wrote the rule.
        """
        return cls(
            id=id,
            origin=BatchOrigin.CORRECTION,
            registered_source_id=registered_source_id,
            model_id=model_id,
            prompt_version=CORRECTION_PROMPT_VERSION,
            started_at=at,
            run_state=RunState.FINISHED,
            finished_at=at,
            rules=(rule,),
        )

    def _require(self, *states: RunState, to: str) -> None:
        if self.run_state not in states:
            raise BatchStateError(
                f"batch {self.id} cannot {to}: its run is {self.run_state}"
            )

    def wait(self) -> Self:
        self._require(RunState.RUNNING, to="wait")
        return dataclasses.replace(self, run_state=RunState.WAITING)

    def resume(self) -> Self:
        self._require(RunState.WAITING, to="resume")
        return dataclasses.replace(self, run_state=RunState.RUNNING)

    def finish(self, proposals: BatchProposals, at: datetime) -> Self:
        self._require(RunState.RUNNING, to="finish")
        return dataclasses.replace(
            self,
            run_state=RunState.FINISHED,
            finished_at=at,
            rules=proposals.rules,
            dropped=proposals.dropped,
            aliases=proposals.aliases,
            parents=proposals.parents,
            catch_alls=proposals.catch_alls,
        )

    def fail(self, at: datetime) -> Self:
        self._require(RunState.RUNNING, RunState.WAITING, to="fail")
        return dataclasses.replace(
            self, run_state=RunState.FAILED, finished_at=at
        )

    def retire(self) -> Self:
        if self.state is not BatchState.PENDING:
            raise BatchStateError(
                f"only a pending batch retires; batch {self.id} is"
                + f" {self.state}"
            )
        return dataclasses.replace(self, state=BatchState.RETIRED)

    # -- review (D22, D33, D34) ---------------------------------------------

    @property
    def replaced_rule_ids(self) -> tuple[RuleId, ...]:
        return tuple(
            r.replaces_rule_id
            for r in self.rules
            if r.replaces_rule_id is not None
        )

    def _require_review(self, *states: BatchState, to: str) -> None:
        if self.state not in states:
            raise BatchWrongStateError(
                f"batch {self.id} cannot {to}: it is {self.state}"
            )

    def approve(self) -> Self:
        """Approve every pending or failed rule, pending alias, parent and
        anchored catch-all; an alias Jev rejected waits for the owner."""
        self._require_review(BatchState.PENDING, to="be approved")
        self._require(RunState.FINISHED, to="be approved")
        return dataclasses.replace(
            self,
            state=BatchState.APPROVED,
            rules=tuple(
                dataclasses.replace(r, state=RuleProposalState.APPROVED)
                if r.state in _APPROVABLE_RULE_STATES
                else r
                for r in self.rules
            ),
            aliases=tuple(
                dataclasses.replace(a, state=AliasProposalState.APPROVED)
                if a.state is AliasProposalState.PENDING
                else a
                for a in self.aliases
            ),
            parents=tuple(
                dataclasses.replace(p, state=ProposalState.APPROVED)
                if p.state is ProposalState.PENDING
                else p
                for p in self.parents
            ),
            catch_alls=tuple(
                dataclasses.replace(c, state=ProposalState.APPROVED)
                if c.state is ProposalState.PENDING and c.quote is not None
                else c
                for c in self.catch_alls
            ),
        )

    def approve_rule(self, rule_id: uuid.UUID) -> Self:
        """Approve one pending or failed rule by itself."""
        self._require_review(BatchState.PENDING, to="approve a rule")
        self._require(RunState.FINISHED, to="approve a rule")
        return self._decide_rule(
            rule_id, RuleProposalState.APPROVED
        ).closed_if_decided()

    def reject_rule(self, rule_id: uuid.UUID) -> Self:
        self._require_review(BatchState.PENDING, to="reject a rule")
        return self._decide_rule(
            rule_id, RuleProposalState.REJECTED
        ).closed_if_decided()

    def _decide_rule(
        self, rule_id: uuid.UUID, state: RuleProposalState
    ) -> Self:
        rule = _find(self.rules, rule_id, "RuleProposal")
        if rule.state not in _APPROVABLE_RULE_STATES:
            raise RuleNotPendingError(
                f"rule {rule_id} is {rule.state}; only a pending or failed"
                + " rule is decided"
            )
        return dataclasses.replace(
            self,
            rules=tuple(
                dataclasses.replace(r, state=state) if r.id == rule_id else r
                for r in self.rules
            ),
        )

    def reject_alias(self, alias_id: uuid.UUID) -> Self:
        self._require_review(BatchState.PENDING, to="reject an alias")
        _ = _find(self.aliases, alias_id, "AliasProposal")
        return self._with_alias_state(
            alias_id, AliasProposalState.REJECTED
        ).closed_if_decided()

    def closed_if_decided(self) -> Self:
        """Approved once nothing in it waits for batch approval (D74)."""
        waiting = (
            self.state is not BatchState.PENDING
            or self.run_state is not RunState.FINISHED
            or any(r.state in _APPROVABLE_RULE_STATES for r in self.rules)
            or any(a.state is AliasProposalState.PENDING for a in self.aliases)
            or any(p.state is ProposalState.PENDING for p in self.parents)
            or any(
                c.state is ProposalState.PENDING and c.quote is not None
                for c in self.catch_alls
            )
        )
        return (
            self
            if waiting
            else dataclasses.replace(self, state=BatchState.APPROVED)
        )

    def approve_alias(self, alias_id: uuid.UUID) -> Self:
        """Approve alone an alias Jev rejected, in an approved batch only:
        the material it names is made when the batch is approved (D33)."""
        self._require_review(BatchState.APPROVED, to="approve an alias")
        alias = _find(self.aliases, alias_id, "AliasProposal")
        if alias.state is not AliasProposalState.JEV_REJECTED:
            raise AliasNotRejectedError(
                f"alias {alias_id} is {alias.state}; only an alias Jev"
                + " rejected is approved by itself"
            )
        return self._with_alias_state(alias_id, AliasProposalState.APPROVED)

    def _with_alias_state(
        self, alias_id: uuid.UUID, state: AliasProposalState
    ) -> Self:
        return dataclasses.replace(
            self,
            aliases=tuple(
                dataclasses.replace(a, state=state) if a.id == alias_id else a
                for a in self.aliases
            ),
        )


_APPROVABLE_RULE_STATES: Final = frozenset(
    {RuleProposalState.PENDING, RuleProposalState.FAILED}
)


class _HasId(Protocol):
    @property
    def id(self) -> uuid.UUID: ...


def _find[P: _HasId](proposals: Iterable[P], id: uuid.UUID, kind: str) -> P:
    found = next((p for p in proposals if p.id == id), None)
    if found is None:
        raise EntityNotFoundError(kind, str(id))
    return found
