"""Batch review -> wire mapper for the admin routes.

Shapes per private/specs/contracts/ingestion-report.md.
"""

from src.api.schemas.admin import (
    AliasProposalWire,
    BatchCountsWire,
    BatchDetailWire,
    BatchSourceWire,
    BatchSummaryWire,
    CatchAllProposalWire,
    ComparedWithWire,
    JevAnswerWire,
    JevReadWire,
    ParentProposalWire,
    PreviousRuleWire,
    ProposedNameWire,
    RuleChangeWire,
    RuleProposalWire,
    StepWire,
)
from src.application.read_batches import BatchReview
from src.domain.ingestion.batch_changes import BatchChanges, RuleChange
from src.domain.ingestion.jev import JevRead
from src.domain.ingestion.proposals import (
    BatchOrigin,
    IngestionBatch,
    ProposedStep,
    RuleProposal,
    RuleProposalState,
)


def _read(read: JevRead | None) -> JevReadWire | None:
    if read is None:
        return None
    return JevReadWire(
        model=read.model,
        answers=[
            JevAnswerWire(
                question=question,
                choice=answer.choice,
                probability=answer.probability,
            )
            for question, answer in read.answers.items()
        ],
    )


def _source(review: BatchReview) -> BatchSourceWire | None:
    if review.source is None:
        return None
    return BatchSourceWire(url=review.source.url, place=review.source.place)


def _steps(steps: tuple[ProposedStep, ...]) -> list[StepWire]:
    return [
        StepWire(
            stated_support=s.stated_support,
            quote=s.quote,
            source_url=s.source_url,
        )
        for s in steps
    ]


def _previous_rule(rule: RuleProposal) -> PreviousRuleWire:
    return PreviousRuleWire(
        material=rule.material,
        qualifier=rule.qualifier,
        quote=rule.quote,
        accepted_status=rule.accepted_status.value,
        disposition=rule.disposition.value,
        steps=_steps(rule.steps),
        effective_from=rule.effective_from,
    )


def _change(change: RuleChange | None) -> RuleChangeWire | None:
    if change is None:
        return None
    return RuleChangeWire(
        previous=(
            _previous_rule(change.previous)
            if change.previous is not None
            else None
        ),
        differences=[d.value for d in change.differences],
    )


def _compared_with(changes: BatchChanges | None) -> ComparedWithWire | None:
    if changes is None:
        return None
    return ComparedWithWire(
        id=str(changes.previous.id),
        started_at=changes.previous.started_at,
        state=changes.previous.state.value,
        gone=[_previous_rule(r) for r in changes.gone],
    )


def _rule(
    rule: RuleProposal,
    source_url: str | None,
    changes: BatchChanges | None = None,
) -> RuleProposalWire:
    return RuleProposalWire(
        id=str(rule.id),
        material=rule.material,
        material_slug=rule.material_slug,
        qualifier=rule.qualifier,
        source_wording=rule.source_wording,
        quote=rule.quote,
        source_url=source_url,
        accepted_status=rule.accepted_status.value,
        disposition=rule.disposition.value,
        steps=_steps(rule.steps),
        effective_from=rule.effective_from,
        state=rule.state.value,
        jev_read=_read(rule.jev_read),
        jev_failures=rule.jev_failures,
        replaces_rule_id=(
            str(rule.replaces_rule_id)
            if rule.replaces_rule_id is not None
            else None
        ),
        change=_change(changes.rules.get(rule.id) if changes else None),
    )


def batch_summary_to_wire(review: BatchReview) -> BatchSummaryWire:
    batch = review.batch
    return BatchSummaryWire(
        id=str(batch.id),
        origin=batch.origin.value,
        source=_source(review),
        state=batch.state.value,
        run_state=batch.run_state.value,
        model_id=batch.model_id,
        started_at=batch.started_at,
        finished_at=batch.finished_at,
        counts=BatchCountsWire(
            rules=len(batch.rules),
            failed=sum(
                r.state is RuleProposalState.FAILED for r in batch.rules
            ),
            dropped=len(batch.dropped),
            aliases=len(batch.aliases),
            parents=len(batch.parents),
            catch_alls=len(batch.catch_alls),
        ),
        proposed_name=_proposed_name(batch),
    )


def _proposed_name(batch: IngestionBatch) -> ProposedNameWire | None:
    if (
        batch.origin is not BatchOrigin.DEMAND
        or len(batch.aliases) != 1
        or batch.rules
        or batch.dropped
        or batch.parents
        or batch.catch_alls
    ):
        return None
    [alias] = batch.aliases
    return ProposedNameWire(
        id=str(alias.id),
        alias=alias.alias,
        material=alias.material,
        reason=alias.reason,
        state=alias.state.value,
    )


def batch_detail_to_wire(review: BatchReview) -> BatchDetailWire:
    batch = review.batch
    changes = review.changes
    url = review.source.url if review.source is not None else None
    return BatchDetailWire(
        id=str(batch.id),
        origin=batch.origin.value,
        source=_source(review),
        state=batch.state.value,
        run_state=batch.run_state.value,
        model_id=batch.model_id,
        prompt_version=batch.prompt_version,
        started_at=batch.started_at,
        finished_at=batch.finished_at,
        rules=[_rule(r, url, changes) for r in review.rules_failed_first],
        dropped=[_rule(r, url) for r in batch.dropped],
        aliases=[
            AliasProposalWire(
                id=str(a.id),
                alias=a.alias,
                material=a.material,
                reason=a.reason,
                state=a.state.value,
                jev_read=_read(a.jev_read),
                changed=changes is not None and a.id in changes.aliases,
            )
            for a in batch.aliases
        ],
        parents=[
            ParentProposalWire(
                id=str(p.id),
                name=p.name,
                children=list(p.children),
                state=p.state.value,
            )
            for p in batch.parents
        ],
        catch_alls=[
            CatchAllProposalWire(
                id=str(c.id), quote=c.quote, source_url=url, state=c.state.value
            )
            for c in batch.catch_alls
        ],
        replaced_rule_ids=[str(i) for i in batch.replaced_rule_ids],
        compared_with=_compared_with(changes),
    )
