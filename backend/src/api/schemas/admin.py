"""Wire schemas for the admin batch-review routes.

Shapes per private/specs/contracts/ingestion-report.md.
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel


class BatchSourceWire(BaseModel):
    url: str
    place: str


class BatchCountsWire(BaseModel):
    rules: int
    failed: int
    dropped: int
    aliases: int
    parents: int
    catch_alls: int


class BatchSummaryWire(BaseModel):
    id: str
    origin: str  # "source" | "demand"
    source: BatchSourceWire | None
    state: str  # "pending" | "approved" | "retired"
    run_state: str  # "running" | "waiting" | "finished" | "failed"
    model_id: str
    started_at: datetime
    finished_at: datetime | None
    counts: BatchCountsWire


class BatchListWire(BaseModel):
    batches: list[BatchSummaryWire]


class JevAnswerWire(BaseModel):
    question: str
    choice: str
    probability: float


class JevReadWire(BaseModel):
    model: str
    answers: list[JevAnswerWire]


class StepWire(BaseModel):
    stated_support: str
    quote: str | None


class RuleProposalWire(BaseModel):
    id: str
    material: str
    material_slug: str | None
    qualifier: str | None
    source_wording: str
    quote: str | None
    source_url: str | None
    accepted_status: str
    disposition: str
    steps: list[StepWire]
    effective_from: date | None
    # "pending" | "failed" | "dropped" | "rejected" | "approved"
    state: str
    jev_read: JevReadWire | None
    jev_failures: int
    replaces_rule_id: str | None


class AliasProposalWire(BaseModel):
    id: str
    alias: str
    material: str
    reason: str
    state: str  # "pending" | "jev_rejected" | "rejected" | "approved"
    jev_read: JevReadWire | None


class ParentProposalWire(BaseModel):
    id: str
    name: str
    children: list[str]
    state: str  # "pending" | "rejected" | "approved"


class CatchAllProposalWire(BaseModel):
    id: str
    quote: str | None
    source_url: str | None
    state: str  # "pending" | "rejected" | "approved"


class BatchDetailWire(BaseModel):
    id: str
    origin: str  # "source" | "demand"
    source: BatchSourceWire | None
    state: str  # "pending" | "approved" | "retired"
    run_state: str  # "running" | "waiting" | "finished" | "failed"
    model_id: str
    prompt_version: str
    started_at: datetime
    finished_at: datetime | None
    rules: list[RuleProposalWire]
    dropped: list[RuleProposalWire]
    aliases: list[AliasProposalWire]
    parents: list[ParentProposalWire]
    catch_alls: list[CatchAllProposalWire]
    replaced_rule_ids: list[str]


class AdminErrorWire(BaseModel):
    """`{"error": code}`; `detail` names the conflicting key."""

    error: Literal[
        "not_found",
        "batch_wrong_state",
        "run_not_finished",
        "alias_not_rejected",
        "approval_conflict",
    ]
    detail: str | None = None
