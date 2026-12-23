"""Meeting the current rules again: a qualifier is part of the key (D43).

A proposal meets the current rule on its place, material, qualifier and
effective date; two lines on one material told apart by qualifier each
meet only their own current rule.
"""

import dataclasses
import uuid

from src.domain.ingestion.proposals import (
    BatchProposals,
    ProposedStep,
    RuleProposal,
)
from src.domain.ingestion.reingestion import (
    against_current_rules,
    keeping_borrowed_steps,
)
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
    Disposition,
    Rule,
    StepSource,
)
from tests.utils.builders.knowledge_base import (
    make_material,
    make_rule,
    make_source_document,
)

_BUCKET = make_material(slug="plastic-buckets", canonical_name="plastic bucket")
_SMALL = "Plastic buckets up to 5 gallons"
_LARGE = "Plastic buckets over 5 gallons"


def _current(qualifier: str | None, quote: str) -> Rule:
    return make_rule(
        material_id=_BUCKET.id,
        source_quote=quote,
        qualifier=qualifier,
        extraction_id=uuid.uuid4(),
    )


def _proposal(qualifier: str | None, quote: str) -> RuleProposal:
    return RuleProposal(
        material="plastic bucket",
        material_slug="plastic-buckets",
        qualifier=qualifier,
        source_wording=quote,
        stated_support=quote,
        accepted_status=AcceptedStatus.ACCEPTED,
        disposition=Disposition.CURBSIDE_RECYCLE,
        quote=quote,
    )


def test_each_qualified_line_meets_only_its_own_current_rule() -> None:
    small = _current("up to 5 gallons", _SMALL)
    large = _current("over 5 gallons", "Plastic buckets over 5 gal")
    proposals = BatchProposals(
        rules=(
            _proposal("up to 5 gallons", _SMALL),
            _proposal("over 5 gallons", _LARGE),
        )
    )

    after = against_current_rules(proposals, [small, large], [_BUCKET])

    [changed] = after.rules
    assert changed.qualifier == "over 5 gallons"
    assert changed.replaces_rule_id == large.id


def test_a_line_with_a_new_qualifier_replaces_no_current_rule() -> None:
    small = _current("up to 5 gallons", _SMALL)
    proposals = BatchProposals(rules=(_proposal("over 5 gallons", _LARGE),))

    after = against_current_rules(proposals, [small], [_BUCKET])

    [proposal] = after.rules
    assert proposal.replaces_rule_id is None


def test_an_unqualified_line_does_not_meet_a_qualified_current_rule() -> None:
    small = _current("up to 5 gallons", _SMALL)
    proposals = BatchProposals(rules=(_proposal(None, _SMALL),))

    after = against_current_rules(proposals, [small], [_BUCKET])

    [proposal] = after.rules
    assert proposal.replaces_rule_id is None


def test_qualifier_case_and_spacing_meet_the_same_rule() -> None:
    small = _current("up to 5 gallons", "Plastic buckets up to 5 gal")
    proposals = BatchProposals(rules=(_proposal("Up to  5 gallons ", _SMALL),))

    after = against_current_rules(proposals, [small], [_BUCKET])

    [changed] = after.rules
    assert changed.replaces_rule_id == small.id


def test_items_sharing_one_link_each_become_their_own_material() -> None:
    general = _current(None, "Buckets")
    pail, tub = (
        dataclasses.replace(_proposal(None, name), material=name)
        for name in ("paint pail", "ice cream tub")
    )

    after = against_current_rules(
        BatchProposals(rules=(pail, tub)), [general], [_BUCKET]
    )

    assert [(r.material_slug, r.replaces_rule_id) for r in after.rules] == [
        (None, None),
        (None, None),
    ]


def test_the_stored_materials_own_name_still_meets_its_rule() -> None:
    general = _current(None, "Buckets")
    own = _proposal(None, "Plastic buckets")
    pail = dataclasses.replace(own, id=uuid.uuid4(), material="paint pail")

    after = against_current_rules(
        BatchProposals(rules=(own, pail)), [general], [_BUCKET]
    )

    assert [r.replaces_rule_id for r in after.rules] == [general.id, None]


def test_one_item_with_two_qualifiers_keeps_its_link() -> None:
    lines = (_proposal("small", _SMALL), _proposal("large", _LARGE))

    after = against_current_rules(BatchProposals(rules=lines), [], [_BUCKET])

    assert [r.material_slug for r in after.rules] == ["plastic-buckets"] * 2


def test_items_told_apart_by_qualifier_may_share_a_link() -> None:
    small = _current("up to 5 gallons", _SMALL)
    large = _current("over 5 gallons", _LARGE)
    lines = (
        dataclasses.replace(
            _proposal("up to 5 gallons", _SMALL), material="small bucket"
        ),
        _proposal("over 5 gallons", _LARGE),
    )

    after = against_current_rules(
        BatchProposals(rules=lines), [small, large], [_BUCKET]
    )

    assert after.rules == ()


def test_an_item_does_not_take_the_rule_of_the_materials_own_name() -> None:
    general = _current(None, "Buckets")
    own = dataclasses.replace(_proposal(None, "Buckets"), material_slug=None)
    pail = dataclasses.replace(
        _proposal(None, "Paint pails"), material="paint pail"
    )

    after = against_current_rules(
        BatchProposals(rules=(own, pail)), [general], [_BUCKET]
    )

    [proposal] = after.rules
    assert proposal.material == "paint pail"
    assert (proposal.material_slug, proposal.replaces_rule_id) == (None, None)


def test_a_dropped_link_does_not_leave_a_clash_by_name() -> None:
    pails = make_material(slug="paint-pail", canonical_name="paint pail")
    lines = [
        dataclasses.replace(
            _proposal(None, name), material=name, material_slug=slug
        )
        for name, slug in (
            ("paint pail", "plastic-buckets"),
            ("ice cream tub", "plastic-buckets"),
            ("white pail", "paint-pail"),
        )
    ]

    after = against_current_rules(
        BatchProposals(rules=tuple(lines)), [], [_BUCKET, pails]
    )

    assert [r.material_slug for r in after.rules] == [None, None, None]


_FAQ = "https://denver.gov/faq"
_LIST = "https://denver.gov/list"
_BORROWED = ProposedStep("Empty it.", "Empty it.", source_url=_FAQ)


def _borrowing(
    status: AcceptedStatus,
    *own: ProposedStep,
    says: str = "Empty it.",
    read: str = _LIST,
) -> RuleProposal:
    """The page's line met again, over a live rule with a borrowed step."""
    faq = make_source_document(url=_FAQ, source_text=says)
    live = dataclasses.replace(
        _current(None, "Plastic buckets."),
        preparation_steps=("Empty it.",),
        step_sources=(StepSource("Empty it.", faq.id),),
    )
    met = dataclasses.replace(
        _proposal(None, _SMALL),
        accepted_status=status,
        replaces_rule_id=live.id,
        steps=own,
    )
    [after] = keeping_borrowed_steps(
        BatchProposals(rules=(met,)), [live], [], [faq], read
    ).rules
    return after


def test_a_replacement_keeps_the_step_borrowed_from_another_page() -> None:
    assert _borrowing(AcceptedStatus.ACCEPTED).steps == (_BORROWED,)


def test_a_borrowed_step_the_page_now_says_itself_is_not_repeated() -> None:
    own = ProposedStep("Empty it", "Empty it.")

    assert _borrowing(AcceptedStatus.ACCEPTED, own).steps == (own,)


def test_a_replacement_that_rejects_the_item_keeps_no_borrowed_step() -> None:
    assert _borrowing(AcceptedStatus.REJECTED).steps == ()


def test_a_step_its_page_no_longer_says_is_not_kept() -> None:
    after = _borrowing(AcceptedStatus.ACCEPTED, says="Rinse it.")

    assert after.steps == ()


def test_a_page_does_not_borrow_from_itself() -> None:
    assert _borrowing(AcceptedStatus.ACCEPTED, read=_FAQ).steps == ()


def test_a_step_borrowed_by_a_rule_still_waiting_is_kept() -> None:
    faq = make_source_document(url=_FAQ, source_text="Empty it.")
    small = _proposal("up to 5 gallons", _SMALL)
    large = _proposal("over 5 gallons", _LARGE)
    waiting = dataclasses.replace(small, steps=(_BORROWED,))

    after = keeping_borrowed_steps(
        BatchProposals(rules=(small, large)), [], [waiting], [faq], _LIST
    )

    assert [r.steps for r in after.rules] == [(_BORROWED,), ()]
