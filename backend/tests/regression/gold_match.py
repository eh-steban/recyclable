"""The gold comparison (AC-04): approved rules against the gold answers.

A gold answer is matched when an approved rule from its deciding layer's
source quotes the deciding passage -- after `normalize` and case-folding,
one quote holds the other, as the extraction scorer pairs rules (D47) --
and carries the answer's accepted status (the deciding layer's own status
where it has one). Answers with no deciding layer (refusals, unknown
items) are not counted.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from src.domain.quote_normalize import normalize
from tests.regression.gold_set import GoldLayer, GoldQuestion, GoldSet


@dataclass(frozen=True)
class ApprovedRule:
    source: str
    quote: str
    accepted_status: str


@dataclass(frozen=True)
class GoldMatch:
    matched: tuple[str, ...]
    unmatched: tuple[str, ...]

    @property
    def total(self) -> int:
        return len(self.matched) + len(self.unmatched)

    @property
    def share(self) -> float:
        return len(self.matched) / self.total if self.total else 0.0


def deciding_layer(question: GoldQuestion) -> GoldLayer | None:
    answer = question.answer
    if answer is None or answer.deciding_layer is None:
        return None
    return next(
        (
            layer
            for layer in answer.layers
            if layer.layer == answer.deciding_layer
        ),
        None,
    )


def _key(quote: str) -> str:
    return normalize(quote).casefold()


def _matches(layer: GoldLayer, status: str, rule: ApprovedRule) -> bool:
    if rule.source != layer.source or rule.accepted_status != status:
        return False
    gold, approved = _key(layer.quote), _key(rule.quote)
    return gold in approved or approved in gold


def match_gold(gold: GoldSet, rules: Sequence[ApprovedRule]) -> GoldMatch:
    matched: list[str] = []
    unmatched: list[str] = []
    for question in gold.questions:
        layer = deciding_layer(question)
        if layer is None or question.answer is None:
            continue
        status = layer.status or question.answer.accepted_status
        found = any(_matches(layer, status, rule) for rule in rules)
        (matched if found else unmatched).append(question.id)
    return GoldMatch(tuple(matched), tuple(unmatched))


def format_gold_match(result: GoldMatch) -> str:
    lines = [
        "Gold answers whose deciding quote and accepted status match an"
        + f" approved rule: {len(result.matched)}/{result.total}"
        + f" ({result.share:.0%})"
    ]
    if result.unmatched:
        lines.append("Not matched:")
        lines.extend(f"- {question_id}" for question_id in result.unmatched)
    return "\n".join(lines)
