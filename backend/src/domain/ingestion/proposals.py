"""IngestionBatch aggregate: one run's proposals, each with its own state.

Each rule, alias, parent-material and catch-all proposal keeps its own
state (D21, D27, D33). INV-LLM-003: proposals are never rules; only
approval makes a rule current. INV-OPS-002: a run that extracts retires
the source's pending batch; a failed run leaves it pending.
"""

import dataclasses
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Self, override

from src.domain.exceptions import DomainError
from src.domain.ingestion.extraction_llm import ExtractedRule, Extraction
from src.domain.ingestion.registered_source import RegisteredSourceId
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition, RuleId


class BatchOrigin(StrEnum):
    SOURCE = "source"
    DEMAND = "demand"


class BatchState(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    # A later run on the same source took its place before approval.
    RETIRED = "retired"


class RunState(StrEnum):
    RUNNING = "running"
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


@dataclass(frozen=True, slots=True)
class ProposedStep:
    stated_support: str
    # The source passage anchoring finds for the step; None until then.
    quote: str | None = None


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
    # The source passage anchoring finds for the rule; None until then.
    quote: str | None = None
    state: RuleProposalState = RuleProposalState.PENDING
    jev_failures: int = 0
    replaces_rule_id: RuleId | None = None
    id: uuid.UUID = field(default_factory=uuid.uuid4)

    @classmethod
    def from_extracted(cls, rule: ExtractedRule) -> Self:
        return cls(
            material=rule.material,
            source_wording=rule.source_wording,
            stated_support=rule.stated_support,
            accepted_status=rule.accepted_status,
            disposition=rule.disposition,
            steps=tuple(ProposedStep(step) for step in rule.steps),
            effective_from=rule.effective_from,
            qualifier=rule.qualifier,
        )


@dataclass(frozen=True, slots=True)
class AliasProposal:
    material: str
    alias: str
    reason: str
    state: AliasProposalState = AliasProposalState.PENDING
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
    aliases: tuple[AliasProposal, ...] = ()
    parents: tuple[ParentMaterialProposal, ...] = ()
    catch_alls: tuple[CatchAllProposal, ...] = ()

    def __post_init__(self) -> None:
        from_source = self.origin is BatchOrigin.SOURCE
        if from_source != (self.registered_source_id is not None):
            raise ValueError(
                "a batch names its registered source exactly when its"
                + f" origin is source; origin={self.origin}"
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

    def _require_running(self) -> None:
        if self.run_state is not RunState.RUNNING:
            raise BatchStateError(
                f"batch {self.id} has already {self.run_state}"
            )

    def finish(self, extraction: Extraction, at: datetime) -> Self:
        self._require_running()
        catch_alls = (
            (CatchAllProposal(extraction.catch_all),)
            if extraction.catch_all is not None
            else ()
        )
        return dataclasses.replace(
            self,
            run_state=RunState.FINISHED,
            finished_at=at,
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

    def fail(self, at: datetime) -> Self:
        self._require_running()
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
