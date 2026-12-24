"""The approved-data file: its shape, and its rows to and from the domain.

One JSON file holds the current rules that carry an extraction record,
each with that record (its proposal, batch and registered source); the
places, source documents and materials they name; the aliases approval
wrote; and the approved catch-all lines (D39, plan Reference data).
Rows keep their ids.
"""

import uuid
from datetime import date, datetime
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict

from src.domain.ingestion.extraction_llm import StepKind
from src.domain.ingestion.jev import JevAnswer, JevRead
from src.domain.ingestion.proposals import (
    AliasProposal,
    AliasProposalState,
    BatchOrigin,
    BatchState,
    CatchAllProposal,
    IngestionBatch,
    IngestionBatchId,
    ParentMaterialProposal,
    ProposalState,
    ProposedStep,
    RuleProposal,
    RuleProposalState,
    RunState,
)
from src.domain.ingestion.registered_source import (
    RegisteredSource,
    RegisteredSourceId,
    SourceLayer,
)
from src.domain.knowledge_base.catch_all import CatchAllLine
from src.domain.knowledge_base.jurisdiction import (
    Jurisdiction,
    JurisdictionId,
    JurisdictionType,
    SupportedStatus,
)
from src.domain.knowledge_base.material import (
    Material,
    MaterialAlias,
    MaterialCategory,
    MaterialId,
)
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
    Confidence,
    Disposition,
    Rule,
    RuleId,
)
from src.domain.knowledge_base.source import SourceDocument, SourceId


class _Row(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class PlaceRow(_Row):
    id: uuid.UUID
    name: str
    slug: str
    type: JurisdictionType
    country: str
    supported_status: SupportedStatus
    created_at: datetime
    updated_at: datetime
    help_url: str
    parent_id: uuid.UUID | None = None


class SourceRow(_Row):
    id: uuid.UUID
    jurisdiction_id: uuid.UUID
    url: str
    title: str
    authority_level: int
    fetched_at: datetime
    source_text: str
    source_text_hash: str
    effective_date: date | None
    last_reviewed_at: datetime | None


class RegisteredSourceRow(_Row):
    id: uuid.UUID
    url: str
    jurisdiction_id: uuid.UUID
    layer: SourceLayer
    region: str
    pages: str | None
    # The marks are absent from files written before each was added.
    drop_off: bool = False
    in_columns: bool = False


class JevAnswerRow(_Row):
    choice: str
    probability: float
    distribution: dict[str, float]


class JevReadRow(_Row):
    model: str
    answers: dict[str, JevAnswerRow]


class StepRow(_Row):
    stated_support: str
    quote: str | None
    kind: StepKind = StepKind.PREPARE
    source_url: str | None = None


class RuleProposalRow(_Row):
    id: uuid.UUID
    material: str
    material_slug: str | None
    qualifier: str | None
    source_wording: str
    stated_support: str
    quote: str | None
    accepted_status: AcceptedStatus
    disposition: Disposition
    steps: list[StepRow]
    effective_from: date | None
    state: RuleProposalState
    jev_read: JevReadRow | None
    jev_failures: int
    replaces_rule_id: uuid.UUID | None


class AliasProposalRow(_Row):
    id: uuid.UUID
    material: str
    alias: str
    reason: str
    state: AliasProposalState
    jev_read: JevReadRow | None


class ParentProposalRow(_Row):
    id: uuid.UUID
    name: str
    children: list[str]
    state: ProposalState


class CatchAllProposalRow(_Row):
    id: uuid.UUID
    stated_support: str
    quote: str | None
    state: ProposalState


class BatchRow(_Row):
    id: uuid.UUID
    origin: BatchOrigin
    registered_source_id: uuid.UUID | None
    model_id: str
    prompt_version: str
    started_at: datetime
    state: BatchState
    run_state: RunState
    finished_at: datetime | None
    rules: list[RuleProposalRow]
    dropped: list[RuleProposalRow]
    aliases: list[AliasProposalRow]
    parents: list[ParentProposalRow]
    catch_alls: list[CatchAllProposalRow]


class MaterialRow(_Row):
    id: uuid.UUID
    canonical_name: str
    slug: str
    category: MaterialCategory
    parent_id: uuid.UUID | None
    form: str | None = None
    made_of: str | None = None


class StepSourceRow(_Row):
    step: str
    source_document_id: uuid.UUID


class RuleRow(_Row):
    id: uuid.UUID
    jurisdiction_id: uuid.UUID
    material_id: uuid.UUID
    disposition: Disposition
    accepted_status: AcceptedStatus
    source_document_id: uuid.UUID
    source_quote: str
    preparation_steps: list[str]
    exceptions: list[str]
    warnings: list[str]
    confidence: Confidence
    effective_from: date | None
    qualifier: str | None
    # Nullable in the shape so the loader can refuse a rule without its
    # extraction record by name (TR-17), not as a parse error.
    extraction_id: uuid.UUID | None
    # Defaulted, so an export written before D66 still loads.
    step_sources: list[StepSourceRow] = []


class AliasRow(_Row):
    material_id: uuid.UUID
    alias: str
    weight: int
    proposal_id: uuid.UUID | None
    # Defaulted, so an export written before the mark (D72) still loads.
    analogy: bool = False


class CatchAllLineRow(_Row):
    id: uuid.UUID
    source_document_id: uuid.UUID
    quote: str
    batch_id: uuid.UUID


class ApprovedDataFile(_Row):
    version: Literal[1] = 1
    places: list[PlaceRow]
    sources: list[SourceRow]
    registered_sources: list[RegisteredSourceRow]
    batches: list[BatchRow]
    materials: list[MaterialRow]
    rules: list[RuleRow]
    aliases: list[AliasRow]
    catch_all_lines: list[CatchAllLineRow]


# -- domain to rows ------------------------------------------------------------


def place_row(place: Jurisdiction) -> PlaceRow:
    return PlaceRow(
        id=place.id.value,
        name=place.name,
        slug=place.slug,
        type=place.type,
        country=place.country,
        supported_status=place.supported_status,
        created_at=place.created_at,
        updated_at=place.updated_at,
        help_url=place.help_url,
        parent_id=place.parent_id.value if place.parent_id else None,
    )


def source_row(source: SourceDocument) -> SourceRow:
    return SourceRow(
        id=source.id.value,
        jurisdiction_id=source.jurisdiction_id.value,
        url=source.url,
        title=source.title,
        authority_level=source.authority_level,
        fetched_at=source.fetched_at,
        source_text=source.source_text,
        source_text_hash=source.source_text_hash,
        effective_date=source.effective_date,
        last_reviewed_at=source.last_reviewed_at,
    )


def registered_source_row(source: RegisteredSource) -> RegisteredSourceRow:
    return RegisteredSourceRow(
        id=source.id.value,
        url=source.url,
        jurisdiction_id=source.jurisdiction_id.value,
        layer=source.layer,
        region=source.region,
        pages=source.pages,
        drop_off=source.drop_off,
        in_columns=source.in_columns,
    )


def _read_row(read: JevRead | None) -> JevReadRow | None:
    if read is None:
        return None
    return JevReadRow(
        model=read.model,
        answers={
            key: JevAnswerRow(
                choice=a.choice,
                probability=a.probability,
                distribution=dict(a.distribution),
            )
            for key, a in read.answers.items()
        },
    )


def _rule_proposal_row(
    rule: RuleProposal, kept_rule_ids: frozenset[uuid.UUID]
) -> RuleProposalRow:
    replaces = rule.replaces_rule_id
    return RuleProposalRow(
        id=rule.id,
        material=rule.material,
        material_slug=rule.material_slug,
        qualifier=rule.qualifier,
        source_wording=rule.source_wording,
        stated_support=rule.stated_support,
        quote=rule.quote,
        accepted_status=rule.accepted_status,
        disposition=rule.disposition,
        steps=[
            StepRow(
                stated_support=s.stated_support,
                quote=s.quote,
                kind=s.kind,
                source_url=s.source_url,
            )
            for s in rule.steps
        ],
        effective_from=rule.effective_from,
        state=rule.state,
        jev_read=_read_row(rule.jev_read),
        jev_failures=rule.jev_failures,
        # A replaced rule is no longer current, so it is not in the file;
        # the proposal's link to it stays behind with it.
        replaces_rule_id=(
            replaces.value
            if replaces is not None and replaces.value in kept_rule_ids
            else None
        ),
    )


def batch_row(
    batch: IngestionBatch, kept_rule_ids: frozenset[uuid.UUID]
) -> BatchRow:
    return BatchRow(
        id=batch.id.value,
        origin=batch.origin,
        registered_source_id=(
            batch.registered_source_id.value
            if batch.registered_source_id is not None
            else None
        ),
        model_id=batch.model_id,
        prompt_version=batch.prompt_version,
        started_at=batch.started_at,
        state=batch.state,
        run_state=batch.run_state,
        finished_at=batch.finished_at,
        rules=[_rule_proposal_row(r, kept_rule_ids) for r in batch.rules],
        dropped=[_rule_proposal_row(r, kept_rule_ids) for r in batch.dropped],
        aliases=[
            AliasProposalRow(
                id=a.id,
                material=a.material,
                alias=a.alias,
                reason=a.reason,
                state=a.state,
                jev_read=_read_row(a.jev_read),
            )
            for a in batch.aliases
        ],
        parents=[
            ParentProposalRow(
                id=p.id, name=p.name, children=list(p.children), state=p.state
            )
            for p in batch.parents
        ],
        catch_alls=[
            CatchAllProposalRow(
                id=c.id,
                stated_support=c.stated_support,
                quote=c.quote,
                state=c.state,
            )
            for c in batch.catch_alls
        ],
    )


def material_row(material: Material) -> MaterialRow:
    return MaterialRow(
        id=material.id.value,
        canonical_name=material.canonical_name,
        slug=material.slug,
        category=material.category,
        parent_id=(
            material.parent_id.value if material.parent_id is not None else None
        ),
        form=material.form,
        made_of=material.made_of,
    )


def rule_row(rule: Rule) -> RuleRow:
    return RuleRow(
        id=rule.id.value,
        jurisdiction_id=rule.jurisdiction_id.value,
        material_id=rule.material_id.value,
        disposition=rule.disposition,
        accepted_status=rule.accepted_status,
        source_document_id=rule.source_document_id.value,
        source_quote=rule.source_quote,
        preparation_steps=list(rule.preparation_steps),
        exceptions=list(rule.exceptions),
        warnings=list(rule.warnings),
        confidence=rule.confidence,
        effective_from=rule.effective_from,
        qualifier=rule.qualifier,
        extraction_id=rule.extraction_id,
        step_sources=[
            StepSourceRow(
                step=s.step, source_document_id=s.source_document_id.value
            )
            for s in rule.step_sources
        ],
    )


def alias_row(alias: MaterialAlias) -> AliasRow:
    return AliasRow(
        material_id=alias.material_id.value,
        alias=alias.alias,
        weight=alias.weight,
        proposal_id=alias.proposal_id,
        analogy=alias.analogy,
    )


def catch_all_line_row(line: CatchAllLine) -> CatchAllLineRow:
    return CatchAllLineRow(
        id=line.id,
        source_document_id=line.source_document_id.value,
        quote=line.quote,
        batch_id=line.batch_id,
    )


# -- rows to domain ------------------------------------------------------------


def place_of(row: PlaceRow, parent: JurisdictionId | None) -> Jurisdiction:
    return Jurisdiction(
        id=JurisdictionId(row.id),
        name=row.name,
        slug=row.slug,
        type=row.type,
        country=row.country,
        supported_status=row.supported_status,
        created_at=row.created_at,
        updated_at=row.updated_at,
        help_url=row.help_url,
        parent_id=parent,
    )


def source_of(row: SourceRow, place: JurisdictionId) -> SourceDocument:
    return SourceDocument(
        id=SourceId(row.id),
        jurisdiction_id=place,
        url=row.url,
        title=row.title,
        authority_level=row.authority_level,
        fetched_at=row.fetched_at,
        source_text=row.source_text,
        source_text_hash=row.source_text_hash,
        effective_date=row.effective_date,
        last_reviewed_at=row.last_reviewed_at,
    )


def registered_source_of(
    row: RegisteredSourceRow, place: JurisdictionId
) -> RegisteredSource:
    return RegisteredSource(
        id=RegisteredSourceId(row.id),
        url=row.url,
        jurisdiction_id=place,
        layer=row.layer,
        region=row.region,
        pages=row.pages,
        drop_off=row.drop_off,
        in_columns=row.in_columns,
    )


def _read_of(row: JevReadRow | None) -> JevRead | None:
    if row is None:
        return None
    return JevRead(
        model=row.model,
        answers={
            key: JevAnswer(
                choice=a.choice,
                probability=a.probability,
                distribution=dict(a.distribution),
            )
            for key, a in row.answers.items()
        },
    )


def _rule_proposal_of(row: RuleProposalRow) -> RuleProposal:
    return RuleProposal(
        id=row.id,
        material=row.material,
        material_slug=row.material_slug,
        qualifier=row.qualifier,
        source_wording=row.source_wording,
        stated_support=row.stated_support,
        quote=row.quote,
        accepted_status=row.accepted_status,
        disposition=row.disposition,
        steps=tuple(
            ProposedStep(s.stated_support, s.quote, s.kind, s.source_url)
            for s in row.steps
        ),
        effective_from=row.effective_from,
        state=row.state,
        jev_read=_read_of(row.jev_read),
        jev_failures=row.jev_failures,
        replaces_rule_id=(
            RuleId(row.replaces_rule_id)
            if row.replaces_rule_id is not None
            else None
        ),
    )


def batch_of(
    row: BatchRow, registered: RegisteredSourceId | None
) -> IngestionBatch:
    return IngestionBatch(
        id=IngestionBatchId(row.id),
        origin=row.origin,
        registered_source_id=registered,
        model_id=row.model_id,
        prompt_version=row.prompt_version,
        started_at=row.started_at,
        state=row.state,
        run_state=row.run_state,
        finished_at=row.finished_at,
        rules=tuple(_rule_proposal_of(r) for r in row.rules),
        dropped=tuple(_rule_proposal_of(r) for r in row.dropped),
        aliases=tuple(
            AliasProposal(
                id=a.id,
                material=a.material,
                alias=a.alias,
                reason=a.reason,
                state=a.state,
                jev_read=_read_of(a.jev_read),
            )
            for a in row.aliases
        ),
        parents=tuple(
            ParentMaterialProposal(
                id=p.id, name=p.name, children=tuple(p.children), state=p.state
            )
            for p in row.parents
        ),
        catch_alls=tuple(
            CatchAllProposal(
                id=c.id,
                stated_support=c.stated_support,
                quote=c.quote,
                state=c.state,
            )
            for c in row.catch_alls
        ),
    )


def material_of(row: MaterialRow, parent: MaterialId | None) -> Material:
    return Material(
        id=MaterialId(row.id),
        canonical_name=row.canonical_name,
        slug=row.slug,
        category=row.category,
        parent_id=parent,
        form=row.form,
        made_of=row.made_of,
    )
