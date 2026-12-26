"""The gold comparison: gold answers whose deciding quote and accepted
status an approved rule matches (AC-04). Offline; no model call."""

from dataclasses import replace

from tests.regression.gold_match import (
    ApprovedRule,
    deciding_layer,
    format_gold_match,
    match_gold,
)
from tests.regression.gold_set import GoldQuestion, load_gold_set


def _decided(questions: tuple[GoldQuestion, ...]) -> list[GoldQuestion]:
    return [q for q in questions if deciding_layer(q) is not None]


def _rule_for(question: GoldQuestion) -> ApprovedRule:
    layer = deciding_layer(question)
    assert layer is not None and question.answer is not None
    return ApprovedRule(
        source=layer.source,
        quote=layer.quote,
        accepted_status=layer.status or question.answer.accepted_status,
    )


def test_rules_quoting_every_deciding_passage_match_every_gold_answer() -> None:
    gold = load_gold_set()
    decided = _decided(gold.questions)

    result = match_gold(gold, [_rule_for(q) for q in decided])

    assert decided
    assert result.total == len(decided)
    assert result.matched == tuple(q.id for q in decided)
    assert result.share == 1.0


def test_a_rule_whose_quote_holds_the_deciding_quote_matches() -> None:
    gold = load_gold_set()
    [question, *_] = _decided(gold.questions)
    rule = _rule_for(question)

    result = match_gold(
        gold, [replace(rule, quote=f"Recycle these:  {rule.quote.upper()}")]
    )

    assert question.id in result.matched


def test_a_rule_with_another_status_or_source_does_not_match() -> None:
    gold = load_gold_set()
    [question, *_] = _decided(gold.questions)
    rule = _rule_for(question)
    other_status = (
        "rejected" if rule.accepted_status != "rejected" else ("accepted")
    )

    result = match_gold(
        gold,
        [
            replace(rule, accepted_status=other_status),
            replace(rule, source="https://example.gov/elsewhere"),
        ],
    )

    assert question.id in result.unmatched
    assert question.id not in result.matched


def test_a_question_with_no_deciding_layer_is_not_counted() -> None:
    gold = load_gold_set()

    result = match_gold(gold, [])

    assert result.total == len(_decided(gold.questions))
    assert result.total < len(gold.questions)
    assert result.share == 0.0


def test_the_report_states_the_share_and_names_the_misses() -> None:
    gold = load_gold_set()
    [first, *rest] = _decided(gold.questions)

    text = format_gold_match(match_gold(gold, [_rule_for(first)]))

    assert f"1/{1 + len(rest)}" in text
    assert rest[0].id in text
