"""Reviewing a batch: approving it, and rejecting or approving its parts.

Approval makes each pending or failed rule, each pending alias, each
parent and each anchored catch-all approved; a rejected proposal stays
rejected, and an alias Jev rejected stays so until the owner approves it
by itself (D22, D33, D34).
"""

import dataclasses
import uuid
from datetime import UTC, datetime

import pytest

from src.domain.exceptions import EntityNotFoundError
from src.domain.ingestion.proposals import (
    AliasNotRejectedError,
    AliasProposal,
    AliasProposalState,
    BatchProposals,
    BatchState,
    BatchWrongStateError,
    CatchAllProposal,
    IngestionBatch,
    IngestionBatchId,
    ParentMaterialProposal,
    ProposalState,
    RuleProposal,
    RuleProposalState,
)
from src.domain.ingestion.registered_source import RegisteredSourceId
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition, RuleId

_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)


def _rule(
    material: str,
    state: RuleProposalState = RuleProposalState.PENDING,
    replaces: RuleId | None = None,
) -> RuleProposal:
    return RuleProposal(
        material=material,
        source_wording=f"{material} line",
        stated_support=f"{material} is taken",
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
        quote=f"{material} line",
        state=state,
        replaces_rule_id=replaces,
    )


def _batch(proposals: BatchProposals) -> IngestionBatch:
    return IngestionBatch.start_from_source(
        id=IngestionBatchId(uuid.uuid4()),
        registered_source_id=RegisteredSourceId(uuid.uuid4()),
        model_id="claude-opus-5-5",
        prompt_version="extract_rules_v2",
        started_at=_AT,
    ).finish(proposals, _AT)


def test_approval_approves_pending_and_failed_rules_and_keeps_rejected() -> (
    None
):
    pending = _rule("carton")
    failed = _rule("steel can", RuleProposalState.FAILED)
    rejected = _rule("glass jar", RuleProposalState.REJECTED)
    batch = _batch(BatchProposals(rules=(pending, failed, rejected)))

    approved = batch.approve()

    assert approved.state is BatchState.APPROVED
    assert [r.state for r in approved.rules] == [
        RuleProposalState.APPROVED,
        RuleProposalState.APPROVED,
        RuleProposalState.REJECTED,
    ]


def test_approval_leaves_dropped_rules_dropped() -> None:
    dropped = _rule("invented thing", RuleProposalState.DROPPED)
    batch = _batch(BatchProposals(dropped=(dropped,)))

    approved = batch.approve()

    assert [r.state for r in approved.dropped] == [RuleProposalState.DROPPED]


def test_approval_leaves_an_alias_jev_rejected_waiting_for_the_owner() -> None:
    passed = AliasProposal("aluminum can", "soda can", "a soda can")
    jev_rejected = AliasProposal(
        "steel can", "soup can", "a soup can", AliasProposalState.JEV_REJECTED
    )
    batch = _batch(BatchProposals(aliases=(passed, jev_rejected)))

    approved = batch.approve()

    assert [a.state for a in approved.aliases] == [
        AliasProposalState.APPROVED,
        AliasProposalState.JEV_REJECTED,
    ]


def test_approval_approves_parents_and_only_anchored_catch_alls() -> None:
    parent = ParentMaterialProposal("metal can", ("aluminum can", "steel can"))
    anchored = CatchAllProposal("not listed", quote="If an item is not listed")
    unanchored = CatchAllProposal("nothing on the page says so")
    batch = _batch(
        BatchProposals(parents=(parent,), catch_alls=(anchored, unanchored))
    )

    approved = batch.approve()

    assert [p.state for p in approved.parents] == [ProposalState.APPROVED]
    assert [c.state for c in approved.catch_alls] == [
        ProposalState.APPROVED,
        ProposalState.PENDING,
    ]


def test_a_batch_is_approved_once() -> None:
    approved = _batch(BatchProposals(rules=(_rule("carton"),))).approve()

    with pytest.raises(BatchWrongStateError):
        _ = approved.approve()


def test_a_retired_batch_cannot_be_approved() -> None:
    retired = _batch(BatchProposals(rules=(_rule("carton"),))).retire()

    with pytest.raises(BatchWrongStateError):
        _ = retired.approve()


def test_rejecting_a_rule_marks_only_that_rule() -> None:
    kept = _rule("carton")
    rejected = _rule("steel can", RuleProposalState.FAILED)
    batch = _batch(BatchProposals(rules=(kept, rejected)))

    after = batch.reject_rule(rejected.id)

    assert [r.state for r in after.rules] == [
        RuleProposalState.PENDING,
        RuleProposalState.REJECTED,
    ]


def test_deciding_the_last_item_alone_approves_the_batch() -> None:
    first, last = _rule("carton"), _rule("steel can", RuleProposalState.FAILED)
    alias = AliasProposal("steel can", "tin can", "a tin can")
    batch = _batch(BatchProposals(rules=(first, last), aliases=(alias,)))

    halfway = batch.approve_rule(first.id).reject_alias(alias.id)
    approved = halfway.approve_rule(last.id)
    rejected = halfway.reject_rule(last.id)

    assert halfway.state is BatchState.PENDING
    assert approved.state is BatchState.APPROVED
    assert rejected.state is BatchState.APPROVED


@pytest.mark.parametrize(
    "waiting",
    [
        BatchProposals(aliases=(AliasProposal("carton", "box", "a box"),)),
        BatchProposals(parents=(ParentMaterialProposal("box", ("carton",)),)),
        BatchProposals(
            catch_alls=(CatchAllProposal("rest", quote="The rest"),)
        ),
    ],
    ids=["alias", "parent", "catch-all"],
)
def test_a_batch_with_something_undecided_stays_pending(
    waiting: BatchProposals,
) -> None:
    rule = _rule("carton")
    batch = _batch(dataclasses.replace(waiting, rules=(rule,)))

    assert batch.approve_rule(rule.id).state is BatchState.PENDING


def test_what_only_the_owner_can_opt_into_does_not_hold_a_batch_open() -> None:
    rule = _rule("carton")
    doubted = AliasProposal(
        "carton", "box", "a box", AliasProposalState.JEV_REJECTED
    )
    unanchored = CatchAllProposal("nothing on the page says so")
    batch = _batch(
        BatchProposals(
            rules=(rule,), aliases=(doubted,), catch_alls=(unanchored,)
        )
    )

    after = batch.approve_rule(rule.id)

    assert after.state is BatchState.APPROVED
    assert after.approve_alias(doubted.id).aliases[0].state is (
        AliasProposalState.APPROVED
    )


def test_a_dropped_rule_cannot_be_rejected_or_approved() -> None:
    dropped = _rule("invented thing", RuleProposalState.DROPPED)
    batch = _batch(BatchProposals(dropped=(dropped,)))

    with pytest.raises(EntityNotFoundError):
        _ = batch.reject_rule(dropped.id)


def test_a_rule_of_an_approved_batch_cannot_be_rejected() -> None:
    rule = _rule("carton")
    approved = _batch(BatchProposals(rules=(rule,))).approve()

    with pytest.raises(BatchWrongStateError):
        _ = approved.reject_rule(rule.id)


def test_rejecting_an_alias_marks_it_rejected() -> None:
    alias = AliasProposal(
        "steel can", "soup can", "a soup can", AliasProposalState.JEV_REJECTED
    )
    batch = _batch(BatchProposals(aliases=(alias,)))

    after = batch.reject_alias(alias.id)

    assert [a.state for a in after.aliases] == [AliasProposalState.REJECTED]


def test_an_unknown_alias_is_not_found() -> None:
    batch = _batch(BatchProposals())

    with pytest.raises(EntityNotFoundError):
        _ = batch.reject_alias(uuid.uuid4())


def test_an_alias_jev_rejected_is_approved_alone_in_an_approved_batch() -> None:
    alias = AliasProposal(
        "steel can", "soup can", "a soup can", AliasProposalState.JEV_REJECTED
    )
    approved = _batch(BatchProposals(aliases=(alias,))).approve()

    after = approved.approve_alias(alias.id)

    assert [a.state for a in after.aliases] == [AliasProposalState.APPROVED]
    assert after.state is BatchState.APPROVED


def test_only_an_alias_jev_rejected_is_approved_alone() -> None:
    alias = AliasProposal("aluminum can", "soda can", "a soda can")
    approved = _batch(BatchProposals(aliases=(alias,))).approve()

    with pytest.raises(AliasNotRejectedError):
        _ = approved.approve_alias(alias.id)


def test_an_alias_of_a_pending_batch_cannot_be_approved_alone() -> None:
    alias = AliasProposal(
        "steel can", "soup can", "a soup can", AliasProposalState.JEV_REJECTED
    )
    batch = _batch(BatchProposals(aliases=(alias,)))

    with pytest.raises(BatchWrongStateError):
        _ = batch.approve_alias(alias.id)


def test_an_alias_of_a_retired_batch_cannot_be_approved_alone() -> None:
    alias = AliasProposal(
        "steel can", "soup can", "a soup can", AliasProposalState.JEV_REJECTED
    )
    retired = _batch(BatchProposals(aliases=(alias,))).retire()

    with pytest.raises(BatchWrongStateError):
        _ = retired.approve_alias(alias.id)


def test_the_batch_names_the_rules_it_replaces() -> None:
    old = RuleId(uuid.uuid4())
    batch = _batch(
        BatchProposals(rules=(_rule("carton", replaces=old), _rule("jar")))
    )

    assert batch.replaced_rule_ids == (old,)
