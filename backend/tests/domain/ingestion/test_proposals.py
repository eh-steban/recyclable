"""IngestionBatch: a run's proposals, each with its own state."""

import uuid
from datetime import UTC, datetime

import pytest

from src.domain.ingestion.extraction_llm import (
    ExtractedAlias,
    ExtractedParent,
    ExtractedRule,
    Extraction,
)
from src.domain.ingestion.proposals import (
    AliasProposalState,
    BatchOrigin,
    BatchState,
    BatchStateError,
    IngestionBatch,
    IngestionBatchId,
    ProposalState,
    RuleProposalState,
    RunState,
)
from src.domain.ingestion.registered_source import RegisteredSourceId
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition

_STARTED = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
_FINISHED = datetime(2026, 12, 13, 9, 5, tzinfo=UTC)


def _started_batch() -> IngestionBatch:
    return IngestionBatch.start_from_source(
        id=IngestionBatchId(uuid.uuid4()),
        registered_source_id=RegisteredSourceId(uuid.uuid4()),
        model_id="claude-opus-5-5",
        prompt_version="extract_rules_v1",
        started_at=_STARTED,
    )


def _steel_can_extraction() -> Extraction:
    return Extraction(
        rules=(
            ExtractedRule(
                material="steel can",
                source_wording=(
                    "Tin and steel cans, like soup, fruit, vegetable, and"
                    + " pet food cans"
                ),
                stated_support="Denver accepts tin and steel cans.",
                accepted_status=AcceptedStatus.ACCEPTED,
                disposition=Disposition.CURBSIDE_RECYCLE,
                steps=("All items should be empty and free of food residue.",),
            ),
        ),
        aliases=(
            ExtractedAlias(
                material="steel can",
                alias="tin can",
                reason="Tin cans are tin-plated steel.",
            ),
        ),
        parents=(
            ExtractedParent(
                name="metal can", children=("aluminum can", "steel can")
            ),
        ),
        catch_all="Items the page does not list do not go in recycling.",
    )


def test_a_started_batch_is_pending_and_running_with_no_proposals() -> None:
    batch = _started_batch()

    assert batch.origin is BatchOrigin.SOURCE
    assert batch.state is BatchState.PENDING
    assert batch.run_state is RunState.RUNNING
    assert batch.finished_at is None
    assert batch.rules == ()
    assert batch.catch_alls == ()


def test_a_finished_run_holds_every_proposal_as_pending() -> None:
    batch = _started_batch().finish(_steel_can_extraction(), _FINISHED)

    assert batch.run_state is RunState.FINISHED
    assert batch.finished_at == _FINISHED
    assert batch.state is BatchState.PENDING
    [rule] = batch.rules
    assert rule.material == "steel can"
    assert rule.stated_support == "Denver accepts tin and steel cans."
    assert rule.state is RuleProposalState.PENDING
    assert rule.quote is None
    assert [step.stated_support for step in rule.steps] == [
        "All items should be empty and free of food residue."
    ]
    [alias] = batch.aliases
    assert (alias.alias, alias.material) == ("tin can", "steel can")
    assert alias.reason == "Tin cans are tin-plated steel."
    assert alias.state is AliasProposalState.PENDING
    [parent] = batch.parents
    assert parent.name == "metal can"
    assert parent.children == ("aluminum can", "steel can")
    assert parent.state is ProposalState.PENDING
    [catch_all] = batch.catch_alls
    assert catch_all.stated_support == (
        "Items the page does not list do not go in recycling."
    )
    assert catch_all.state is ProposalState.PENDING


def test_a_source_with_no_catch_all_line_proposes_none() -> None:
    extraction = Extraction(rules=(), aliases=(), parents=(), catch_all=None)

    batch = _started_batch().finish(extraction, _FINISHED)

    assert batch.catch_alls == ()


def test_a_failed_run_holds_no_proposals() -> None:
    batch = _started_batch().fail(_FINISHED)

    assert batch.run_state is RunState.FAILED
    assert batch.finished_at == _FINISHED
    assert batch.rules == ()


def test_only_a_running_batch_can_finish() -> None:
    finished = _started_batch().finish(_steel_can_extraction(), _FINISHED)

    with pytest.raises(BatchStateError):
        _ = finished.finish(_steel_can_extraction(), _FINISHED)
    with pytest.raises(BatchStateError):
        _ = finished.fail(_FINISHED)


def test_a_pending_batch_retires() -> None:
    batch = _started_batch().finish(_steel_can_extraction(), _FINISHED)

    assert batch.retire().state is BatchState.RETIRED


def test_a_retired_batch_cannot_retire_again() -> None:
    retired = _started_batch().retire()

    with pytest.raises(BatchStateError):
        _ = retired.retire()


def test_a_source_batch_needs_its_registered_source() -> None:
    with pytest.raises(ValueError, match="registered source"):
        _ = IngestionBatch(
            id=IngestionBatchId(uuid.uuid4()),
            origin=BatchOrigin.SOURCE,
            registered_source_id=None,
            model_id="claude-opus-5-5",
            prompt_version="extract_rules_v1",
            started_at=_STARTED,
        )


def test_a_demand_batch_names_no_registered_source() -> None:
    with pytest.raises(ValueError, match="registered source"):
        _ = IngestionBatch(
            id=IngestionBatchId(uuid.uuid4()),
            origin=BatchOrigin.DEMAND,
            registered_source_id=RegisteredSourceId(uuid.uuid4()),
            model_id="claude-opus-5-5",
            prompt_version="extract_rules_v1",
            started_at=_STARTED,
        )
