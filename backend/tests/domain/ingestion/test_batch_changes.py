"""BatchChanges: what the owner must read after a source is run again."""

import uuid
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from src.domain.ingestion.batch_changes import (
    BatchChanges,
    RuleChange,
    RuleDifference,
)
from src.domain.ingestion.proposals import (
    AliasProposal,
    AliasProposalState,
    BatchProposals,
    IngestionBatch,
    IngestionBatchId,
    ProposedStep,
    RuleProposal,
    RuleProposalState,
)
from src.domain.ingestion.registered_source import RegisteredSourceId
from src.domain.knowledge_base.rule import AcceptedStatus, Disposition, RuleId

_AT = datetime(2026, 12, 22, tzinfo=UTC)
_JAR = RuleProposal(
    material="plastic jar",
    source_wording="Plastic jars",
    stated_support="Plastic jars are taken",
    accepted_status=AcceptedStatus.ACCEPTED,
    disposition=Disposition.CURBSIDE_RECYCLE,
    steps=(ProposedStep("rinse", "Rinse jars."), ProposedStep("empty it")),
    quote="Plastic jars are accepted.",
)


def _batch(*rules: RuleProposal, aliases: tuple[AliasProposal, ...] = ()):
    return IngestionBatch.start_from_source(
        id=IngestionBatchId(uuid.uuid4()),
        registered_source_id=RegisteredSourceId(uuid.uuid4()),
        model_id="claude-opus-5-5",
        prompt_version="extract_rules_v2",
        started_at=_AT,
    ).finish(BatchProposals(rules=rules, aliases=aliases), _AT)


def _again(rule: RuleProposal, **changes: object) -> RuleProposal:
    return replace(rule, id=uuid.uuid4(), **changes)


def test_a_rule_that_reads_the_same_is_unchanged() -> None:
    now = _again(
        _JAR,
        quote="Plastic jars  are\naccepted.",
        source_wording="jars",
    )

    changes = BatchChanges.between(_batch(_JAR), _batch(now))

    assert changes.rules == {}
    assert changes.gone == ()


@pytest.mark.parametrize(
    ("difference", "field", "value"),
    [
        (RuleDifference.NAME, "qualifier", "clear"),
        (RuleDifference.ANSWER, "accepted_status", AcceptedStatus.REJECTED),
        (RuleDifference.ANSWER, "disposition", Disposition.LANDFILL),
        (RuleDifference.EFFECTIVE_FROM, "effective_from", date(2027, 1, 1)),
        (RuleDifference.STEPS, "steps", ()),
        (RuleDifference.STEPS, "steps", tuple(reversed(_JAR.steps))),
        (RuleDifference.LINK, "material_slug", "tubs"),
        (RuleDifference.REPLACES, "replaces_rule_id", RuleId(uuid.uuid4())),
        (RuleDifference.QUOTE, "quote", "Plastic jars."),
        (RuleDifference.FLAGGED, "state", RuleProposalState.FAILED),
    ],
)
def test_each_difference_is_named_with_the_rule_as_it_was(
    difference: RuleDifference, field: str, value: object
) -> None:
    now = _again(_JAR, **{field: value})

    changes = BatchChanges.between(_batch(_JAR), _batch(now))

    assert changes.rules == {now.id: RuleChange(_JAR, (difference,))}


@pytest.mark.parametrize(
    ("state", "difference"),
    [
        (RuleProposalState.REJECTED, RuleDifference.REJECTED_BEFORE),
        (RuleProposalState.APPROVED, RuleDifference.APPROVED_BEFORE),
    ],
)
def test_a_rule_the_owner_decided_last_time_is_read_again(
    state: RuleProposalState, difference: RuleDifference
) -> None:
    before = replace(_JAR, state=state)
    now = _again(_JAR)

    changes = BatchChanges.between(_batch(before), _batch(now))

    assert changes.rules[now.id].differences == (difference,)


def test_a_line_split_in_two_shows_one_changed_and_one_new() -> None:
    line = "Catering and pie trays"
    both = replace(
        _JAR, material="aluminum tray", qualifier="catering or pie", quote=line
    )
    catering = _again(both, material="aluminum catering tray", qualifier=None)
    pie = _again(both, material="aluminum pie tray", qualifier=None)

    changes = BatchChanges.between(_batch(both), _batch(catering, pie))

    previous = [changes.rules[r.id].previous for r in (catering, pie)]
    assert previous == [both, None]


def test_two_rules_on_one_item_pair_with_their_own_counterparts() -> None:
    yes = _JAR
    no = _again(
        _JAR,
        accepted_status=AcceptedStatus.REJECTED,
        quote="No jars with food.",
    )

    changes = BatchChanges.between(
        _batch(yes, no), _batch(_again(no), _again(yes))
    )

    assert changes.rules == {}


def test_a_rule_with_no_counterpart_is_gone() -> None:
    tray = _again(_JAR, material="foil tray", quote="Foil trays.")

    changes = BatchChanges.between(_batch(_JAR, tray), _batch(_again(_JAR)))

    assert changes.gone == (tray,)


def test_an_approved_rule_left_out_of_the_new_batch_is_not_gone() -> None:
    approved = replace(_JAR, state=RuleProposalState.APPROVED)

    changes = BatchChanges.between(_batch(approved), _batch())

    assert changes.gone == ()


def test_an_alias_is_read_again_when_its_material_is_linked_elsewhere() -> None:
    alias = AliasProposal("plastic jar", "jelly jar", "said so")
    same = replace(alias, id=uuid.uuid4())

    changes = BatchChanges.between(
        _batch(_JAR, aliases=(alias,)),
        _batch(_again(_JAR, material_slug="tubs"), aliases=(same,)),
    )

    assert changes.aliases == {same.id}


def test_an_alias_approved_last_time_is_read_again() -> None:
    before = AliasProposal(
        "plastic jar", "jelly jar", "said so", AliasProposalState.APPROVED
    )
    now = AliasProposal("plastic jar", "jelly jar", "said so")

    changes = BatchChanges.between(
        _batch(aliases=(before,)), _batch(aliases=(now,))
    )

    assert changes.aliases == {now.id}


def test_an_alias_is_changed_when_new_moved_or_differently_judged() -> None:
    can = AliasProposal("aluminum can", "soda can", "said so")
    cup = AliasProposal("plastic cup", "yogurt cup", "said so")
    same = replace(can, id=uuid.uuid4(), reason="other words")
    moved = replace(can, id=uuid.uuid4(), material="steel can")
    judged = replace(
        cup, id=uuid.uuid4(), state=AliasProposalState.JEV_REJECTED
    )
    new = AliasProposal("aluminum can", "pop can", "said so")

    changes = BatchChanges.between(
        _batch(aliases=(can, cup)),
        _batch(aliases=(same, moved, judged, new)),
    )

    assert changes.aliases == {moved.id, judged.id, new.id}


_ALIAS = AliasProposal("plastic jar", "jelly jar", "said so")
_LINKED = replace(_JAR, material_slug="tubs")
_CLEAR = replace(_LINKED, qualifier="clear", quote="Clear jars.")


@pytest.mark.parametrize(
    ("before", "now"),
    [
        ((_LINKED,), ()),
        ((_LINKED,), (replace(_LINKED, state=RuleProposalState.REJECTED),)),
        ((), (_LINKED,)),
    ],
)
def test_an_alias_is_read_again_when_its_names_link_comes_or_goes(
    before: tuple[RuleProposal, ...], now: tuple[RuleProposal, ...]
) -> None:
    alias = replace(_ALIAS, id=uuid.uuid4())

    changes = BatchChanges.between(
        _batch(*before, aliases=(_ALIAS,)),
        _batch(*(_again(r) for r in now), aliases=(alias,)),
    )

    assert changes.aliases == {alias.id}


@pytest.mark.parametrize(
    ("before", "extra"), [((_JAR,), (_CLEAR,)), ((_JAR, _CLEAR), ())]
)
def test_a_rule_is_read_again_when_another_rule_moves_its_name(
    before: tuple[RuleProposal, ...], extra: tuple[RuleProposal, ...]
) -> None:
    now = _again(_JAR)

    changes = BatchChanges.between(
        _batch(*before), _batch(now, *(_again(r) for r in extra))
    )

    assert changes.rules[now.id].differences == (RuleDifference.LINK,)


def test_an_alias_stored_as_an_analogy_is_always_read() -> None:
    now = replace(_ALIAS, id=uuid.uuid4())

    changes = BatchChanges.between(
        _batch(aliases=(_ALIAS,)), _batch(aliases=(now,)), ["Jelly jar"]
    )

    assert changes.aliases == {now.id}


def test_approving_a_batch_does_not_make_its_aliases_changed() -> None:
    now = replace(_ALIAS, id=uuid.uuid4())

    changes = BatchChanges.between(
        _batch(aliases=(_ALIAS,)), _batch(aliases=(now,)).approve()
    )

    assert changes.aliases == frozenset()
