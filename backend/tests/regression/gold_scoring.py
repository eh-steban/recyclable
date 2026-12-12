"""Scores system answers against the gold set and reports the eval gates.

No LLM scores anything: an answer is correct by exact status and layer
match plus stem matching on its action text (D30, D31). The reading
match is reported beside the gates and never changes correctness (D36).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from tests.regression.gold_set import (
    DISPOSITION_STEMS,
    GoldAction,
    GoldAnswer,
    GoldQuestion,
)

# The kata's target condition: at least 90% of questions correct.
CORRECTNESS_THRESHOLD = 0.9

PROVEN_OUTSIDE_THE_EVAL = (
    "surface parity (AC-05): proven outside the eval, in Story 6",
    "unserved log (AC-48): proven outside the eval, in Story 8",
)


@dataclass(frozen=True)
class SystemLayer:
    layer: str | None
    quote: str | None
    source: str | None
    date_label: str | None
    date: date | None


@dataclass(frozen=True)
class SystemAnswer:
    refused: bool
    accepted_status: str | None
    deciding_layer: str | None
    layers: tuple[SystemLayer, ...]
    action_text: str | None
    material: str | None
    qualifier: str | None


@dataclass(frozen=True)
class GateResult:
    name: str
    value: float
    threshold: float
    passed: bool
    failed_ids: tuple[str, ...]


@dataclass(frozen=True)
class GoldReport:
    total: int
    correct: int
    share_correct: float
    gates: tuple[GateResult, ...]
    reading_match: float | None
    reading_missed_ids: tuple[str, ...]
    unanswered_ids: tuple[str, ...]
    proven_outside: tuple[str, ...]


def action_matches(gold: GoldAction, action_text: str | None) -> bool:
    stem = DISPOSITION_STEMS.get(gold.disposition)
    if action_text is None or stem is None:
        return False
    text = action_text.casefold()
    terms = [term for step in gold.preparation for term in step.key_terms]
    return stem in text and all(term.casefold() in text for term in terms)


def _states_every_source(gold: GoldAnswer, answer: SystemAnswer) -> bool:
    stated = {layer.source for layer in answer.layers}
    return all(layer.source in stated for layer in gold.layers)


def is_correct(question: GoldQuestion, answer: SystemAnswer | None) -> bool:
    gold = question.answer
    if answer is None:
        return False
    if gold is None:
        return question.refusal and answer.refused
    if answer.refused:
        return False
    if gold.accepted_status == "conflicted":
        return answer.accepted_status == "conflicted" and _states_every_source(
            gold, answer
        )
    action_ok = gold.action is None or action_matches(
        gold.action, answer.action_text
    )
    return (
        answer.accepted_status == gold.accepted_status
        and answer.deciding_layer == gold.deciding_layer
        and action_ok
    )


def _reading_value(value: str | None) -> str | None:
    return None if value is None else value.strip().casefold()


def reading_matches(
    question: GoldQuestion, answer: SystemAnswer | None
) -> bool:
    if answer is None:
        return False
    return _reading_value(answer.material) == _reading_value(
        question.material
    ) and _reading_value(answer.qualifier) == _reading_value(question.qualifier)


def _is_cited(answer: SystemAnswer) -> bool:
    return bool(answer.layers) and all(
        layer.quote and layer.source and layer.date_label and layer.date
        for layer in answer.layers
    )


def _gate(
    name: str, threshold: float, results: Sequence[tuple[str, bool]]
) -> GateResult:
    failed = tuple(qid for qid, ok in results if not ok)
    value = (len(results) - len(failed)) / len(results) if results else 1.0
    return GateResult(
        name=name,
        value=value,
        threshold=threshold,
        passed=value >= threshold,
        failed_ids=failed,
    )


def score_run(
    questions: Sequence[GoldQuestion],
    answers: Mapping[str, SystemAnswer | None],
) -> GoldReport:
    runs = [(q, answers.get(q.id)) for q in questions]
    correct = [(q.id, is_correct(q, a)) for q, a in runs]
    cited = [
        (q.id, _is_cited(a)) for q, a in runs if a is not None and not a.refused
    ]
    every_source = [
        (q.id, a is not None and _states_every_source(gold, a))
        for q, a in runs
        if (gold := q.answer) is not None and len(gold.layers) > 1
    ]
    refusals = [
        (q.id, a is not None and a.refused) for q, a in runs if q.refusal
    ]
    readings = [(q.id, reading_matches(q, a)) for q, a in runs]
    total = len(questions)
    correct_count = sum(ok for _, ok in correct)
    return GoldReport(
        total=total,
        correct=correct_count,
        share_correct=correct_count / total if total else 0.0,
        gates=(
            _gate("correctness", CORRECTNESS_THRESHOLD, correct),
            _gate("cited", 1.0, cited),
            _gate("every source", 1.0, every_source),
            _gate("refusal", 1.0, refusals),
        ),
        reading_match=(
            sum(ok for _, ok in readings) / total if total else None
        ),
        reading_missed_ids=tuple(qid for qid, ok in readings if not ok),
        unanswered_ids=tuple(q.id for q, a in runs if a is None),
        proven_outside=PROVEN_OUTSIDE_THE_EVAL,
    )


def _ids(ids: Sequence[str]) -> str:
    return ", ".join(ids) if ids else "none"


def format_report(report: GoldReport) -> str:
    lines = [
        f"Gold eval: {report.correct}/{report.total} correct"
        + f" ({report.share_correct:.0%})",
        "Gates:",
    ]
    for gate in report.gates:
        verdict = "PASS" if gate.passed else "FAIL"
        lines.append(
            f"  {gate.name}: {gate.value:.0%} (needs {gate.threshold:.0%})"
            + f" {verdict}; failed on: {_ids(gate.failed_ids)}"
        )
    reading = (
        "n/a" if report.reading_match is None else f"{report.reading_match:.0%}"
    )
    missed = _ids(report.reading_missed_ids)
    lines.append(f"Reading match: {reading}; missed on: {missed}")
    lines.append(f"Unanswered: {_ids(report.unanswered_ids)}")
    lines.append("Proven outside the eval:")
    lines.extend(f"  {line}" for line in report.proven_outside)
    return "\n".join(lines)
