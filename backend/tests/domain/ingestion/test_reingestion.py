"""Meeting the current rules again: a qualifier is part of the key (D43).

A proposal meets the current rule on its place, material, qualifier and
effective date; two lines on one material told apart by qualifier each
meet only their own current rule.
"""

import uuid

from src.domain.ingestion.proposals import BatchProposals, RuleProposal
from src.domain.ingestion.reingestion import against_current_rules
from src.domain.knowledge_base.rule import (
    AcceptedStatus,
    Disposition,
    Rule,
)
from tests.utils.builders.knowledge_base import make_material, make_rule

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
