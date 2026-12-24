"""Wire schemas for the admin batch-review routes.

Shapes per private/specs/contracts/ingestion-report.md.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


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


class ProposedNameWire(BaseModel):
    id: str
    alias: str
    material: str
    reason: str
    state: str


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
    # Set only on a demand batch that proposes one alias and nothing else.
    proposed_name: ProposedNameWire | None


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
    # Set when quoted from another page than the rule's own.
    source_url: str | None


class PreviousRuleWire(BaseModel):
    """The rule as the source's previous batch proposed it."""

    material: str
    qualifier: str | None
    quote: str | None
    accepted_status: str
    disposition: str
    steps: list[StepWire]
    effective_from: date | None


class RuleChangeWire(BaseModel):
    # Null for a rule the previous batch did not have.
    previous: PreviousRuleWire | None
    # "name" | "answer" | "effective_from" | "steps" | "quote" |
    # "flagged" | "link" | "replaces" | "rejected_before" |
    # "approved_before"
    differences: list[str]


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
    # Null when unchanged, or when the batch has no `compared_with`.
    change: RuleChangeWire | None


class AliasProposalWire(BaseModel):
    id: str
    alias: str
    material: str
    reason: str
    state: str  # "pending" | "jev_rejected" | "rejected" | "approved"
    jev_read: JevReadWire | None
    changed: bool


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


class ComparedWithWire(BaseModel):
    """The source's previous batch, which the changes are measured from."""

    id: str
    started_at: datetime
    state: str  # "pending" | "approved" | "retired"
    # Its unapproved rules this batch has no counterpart for.
    gone: list[PreviousRuleWire]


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
    compared_with: ComparedWithWire | None


class LiveRuleWire(BaseModel):
    id: str
    material: str
    material_slug: str
    qualifier: str | None
    accepted_status: str
    disposition: str
    quote: str
    source_url: str
    steps: list[str]
    effective_from: date | None
    confidence: str  # "high" | "medium" | "low"
    extraction_id: str | None


class LiveRulesWire(BaseModel):
    place: str
    rules: list[LiveRuleWire]


type _Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1)
]


class RuleCorrectionWire(BaseModel):
    """The owner's corrected version of a live rule."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    accepted_status: Literal["accepted", "rejected", "conditional", "unknown"]
    disposition: Literal[
        "curbside_recycle",
        "dropoff",
        "compost",
        "landfill",
        "hazardous_waste",
        "donate",
        "unknown",
    ]
    qualifier: _Text | None = None
    effective_from: date | None = None
    steps: list[_Text] = []
    stated_support: _Text


class CandidateWire(BaseModel):
    id: str
    url: str
    title: str | None
    state: Literal["listed", "refused", "approved"]
    official: bool | None
    layer: Literal["state", "local"] | None
    domain_class: Literal["gov", "hauler", "news", "other"] | None
    trust_weight: int | None
    refusal: str | None
    found_at: datetime


class CandidatesWire(BaseModel):
    place: str
    candidates: list[CandidateWire]


class CandidateApprovalWire(BaseModel):
    """Registration's region, a PDF's pages, and whether the page is a
    drop-off site's."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    region: str
    pages: str | None = None
    drop_off: bool = False


class BatchApprovalWire(BaseModel):
    """The pending aliases a batch approval writes marked as analogies
    (D72)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    analogies: list[uuid.UUID] = []


class AliasApprovalWire(BaseModel):
    """Whether an alias approved alone is written as an analogy (D72)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    analogy: bool = False


class AdminErrorWire(BaseModel):
    """`{"error": code}`; `detail` names the conflicting key."""

    error: Literal[
        "not_found",
        "batch_wrong_state",
        "run_not_finished",
        "alias_not_rejected",
        "rule_not_pending",
        "rule_not_current",
        "approval_conflict",
        "candidate_not_listed",
        "place_changed",
        "registration_refused",
        "not_anchored",
        "invalid_registration",
        "jev_unavailable",
    ]
    detail: str | None = None


class PlaceTakesWire(BaseModel):
    kind: str
    # The names of the kind it holds for; every one when empty.
    only: list[str]
    limit: str | None
    quote: str
    source_url: str


class PlaceReviewWire(BaseModel):
    verdict: Literal["right", "wrong"]
    note: str | None = None


class ListedPlaceWire(BaseModel):
    """A listed drop-off place, or a home pickup in `place`. `mark` stands
    for what the listing says, and `review` is the owner's last."""

    name: str
    mark: str
    place: str | None
    address: str | None
    phone: str | None
    who: str | None
    fee: str | None
    hours: str | None
    takes: list[PlaceTakesWire]
    review: PlaceReviewWire | None
    changed: bool


class PlacesWire(BaseModel):
    places: list[ListedPlaceWire]


class PlaceReviewRequestWire(PlaceReviewWire):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    name: str
    mark: str
    note: str | None = Field(default=None, max_length=1000)
