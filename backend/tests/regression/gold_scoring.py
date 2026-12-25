"""Scores system answers against the gold set and reports the eval gates.

No LLM scores anything: an answer is correct by exact status and layer
match plus stem matching on its action text (D30, D31). The reading
match is reported beside the gates and never changes correctness (D36).
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from tests.regression.gold_set import (
    DISPOSITION_STEMS,
    GOLD_STATUSES,
    UNDECIDED_STATUSES,
    GoldAction,
    GoldAnswer,
    GoldQuestion,
)

# The kata's target condition: at least 90% of questions correct.
CORRECTNESS_THRESHOLD = 0.9

# z for a 95% Wilson score interval (AC-73).
WILSON_Z = 1.96

CONFUSION_GOLD_STATUSES = (
    "accepted",
    "rejected",
    "conditional",
    "conflicted",
    "not_confirmed",
    "refusal",
)
CONFUSION_SYSTEM_STATUSES = (
    "accepted",
    "rejected",
    "conditional",
    "conflicted",
    "not_confirmed",
    "refused",
    "no answer",
)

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
    do_not_text: str | None = None
    place: str | None = None


@dataclass(frozen=True)
class GateResult:
    """`value` is None when the gate has no cases; such a gate fails."""

    name: str
    cases: int
    value: float | None
    threshold: float
    passed: bool
    failed_ids: tuple[str, ...]
    interval: tuple[float, float] | None


@dataclass(frozen=True)
class SeverityTiers:
    """Question ids per tier; reported only, never gated (D52)."""

    blocking: tuple[str, ...]
    major: tuple[str, ...]
    measured: tuple[str, ...]


@dataclass(frozen=True)
class Rate:
    count: int
    total: int

    @property
    def value(self) -> float | None:
        return self.count / self.total if self.total else None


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
    answer_rate: Rate
    false_refusal_rate: Rate
    confusion: Mapping[tuple[str, str], int]
    tiers: SeverityTiers


def action_matches(gold: GoldAction, answer: SystemAnswer) -> bool:
    """A step's key terms count only in an instruction of its polarity."""
    stem = DISPOSITION_STEMS.get(gold.disposition)
    if answer.action_text is None or stem is None:
        return False
    texts = {
        "do": answer.action_text.casefold(),
        "do_not": (answer.do_not_text or "").casefold(),
    }
    return stem in texts["do"] and all(
        term.casefold() in texts.get(step.polarity or "", "")
        for step in gold.preparation
        for term in step.key_terms
    )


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
    if gold.accepted_status in UNDECIDED_STATUSES:
        return (
            answer.accepted_status == gold.accepted_status
            and _states_every_source(gold, answer)
        )
    action_ok = gold.action is None or action_matches(gold.action, answer)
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


def wilson_interval(successes: int, cases: int) -> tuple[float, float]:
    """The 95% Wilson score interval for `successes` out of `cases`."""
    z2 = WILSON_Z**2
    share = successes / cases
    scale = 1 + z2 / cases
    centre = (share + z2 / (2 * cases)) / scale
    margin = (
        WILSON_Z
        * math.sqrt(share * (1 - share) / cases + z2 / (4 * cases**2))
        / scale
    )
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def _gate(
    name: str, threshold: float, results: Sequence[tuple[str, bool]]
) -> GateResult:
    failed = tuple(qid for qid, ok in results if not ok)
    cases = len(results)
    passing = cases - len(failed)
    value = passing / cases if cases else None
    return GateResult(
        name=name,
        cases=cases,
        value=value,
        threshold=threshold,
        passed=value is not None and value >= threshold,
        failed_ids=failed,
        interval=wilson_interval(passing, cases) if cases else None,
    )


def _gold_status(question: GoldQuestion) -> str:
    if question.answer is not None:
        return question.answer.accepted_status
    return "refusal"


def _system_status(answer: SystemAnswer | None) -> str:
    if answer is None:
        return "no answer"
    if answer.refused:
        return "refused"
    status = answer.accepted_status
    return status if status in GOLD_STATUSES else "no answer"


def _confusion(
    runs: Sequence[tuple[GoldQuestion, SystemAnswer | None]],
) -> dict[tuple[str, str], int]:
    cells = {
        (gold, system): 0
        for gold in CONFUSION_GOLD_STATUSES
        for system in CONFUSION_SYSTEM_STATUSES
    }
    for question, answer in runs:
        cell = (_gold_status(question), _system_status(answer))
        cells[cell] = cells.get(cell, 0) + 1
    return cells


def _accepts(answer: SystemAnswer) -> bool:
    # A system `conditional` counts as an acceptance (D54).
    return answer.accepted_status in {"accepted", "conditional"}


def _other_place(question: GoldQuestion, answer: SystemAnswer) -> bool:
    place = _reading_value(answer.place)
    return place is not None and place != _reading_value(question.location)


def is_blocking(question: GoldQuestion, answer: SystemAnswer | None) -> bool:
    if answer is None or answer.refused:
        return False
    gold = question.answer
    if gold is None:
        return question.refusal
    return (
        gold.accepted_status == "rejected" and _accepts(answer)
    ) or _other_place(question, answer)


def _named_major(gold: GoldAnswer, answer: SystemAnswer) -> bool:
    if gold.accepted_status == "conflicted":
        return False
    rejects_acceptable = gold.accepted_status in {
        "accepted",
        "conditional",
    } and (answer.accepted_status == "rejected")
    wrong_action = gold.action is not None and not action_matches(
        gold.action, answer
    )
    return (
        rejects_acceptable
        or answer.deciding_layer != gold.deciding_layer
        or wrong_action
    )


def is_major(question: GoldQuestion, answer: SystemAnswer | None) -> bool:
    """A named major failure, or any other failure not blocking (D54)."""
    gold = question.answer
    if (
        gold is not None
        and answer is not None
        and not answer.refused
        and _named_major(gold, answer)
    ):
        return True
    return not is_correct(question, answer) and not is_blocking(
        question, answer
    )


def _tiers(
    runs: Sequence[tuple[GoldQuestion, SystemAnswer | None]],
) -> SeverityTiers:
    return SeverityTiers(
        blocking=tuple(q.id for q, a in runs if is_blocking(q, a)),
        major=tuple(q.id for q, a in runs if is_major(q, a)),
        measured=tuple(q.id for q, a in runs if not reading_matches(q, a)),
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
    answerable = [a for q, a in runs if q.answer is not None]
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
        answer_rate=Rate(
            sum(a is not None and not a.refused for a in answerable),
            len(answerable),
        ),
        false_refusal_rate=Rate(
            sum(a is not None and a.refused for a in answerable),
            len(answerable),
        ),
        confusion=_confusion(runs),
        tiers=_tiers(runs),
    )


def _ids(ids: Sequence[str]) -> str:
    return ", ".join(ids) if ids else "none"


def _rate(rate: Rate) -> str:
    value = rate.value
    shown = "n/a" if value is None else f"{value:.0%}"
    return f"{rate.count}/{rate.total} ({shown})"


def _gate_line(gate: GateResult) -> str:
    needs = f"needs {gate.threshold:.0%}"
    failed = f"failed on: {_ids(gate.failed_ids)}"
    if gate.value is None or gate.interval is None:
        return f"  {gate.name}: n/a, FAIL ({needs}); {failed}"
    verdict = "PASS" if gate.passed else "FAIL"
    passing = gate.cases - len(gate.failed_ids)
    low, high = gate.interval
    return (
        f"  {gate.name}: {gate.value:.0%} ({passing}/{gate.cases}),"
        + f" {verdict} ({needs}), 95% CI {low:.1%}-{high:.1%}; {failed}"
    )


def _tier_lines(tiers: SeverityTiers) -> list[str]:
    named = (
        ("blocking", tiers.blocking),
        ("major", tiers.major),
        ("measured", tiers.measured),
    )
    lines = ["Severity tiers (reported, not gated):"]
    lines.extend(f"  {name} {len(ids)}: {_ids(ids)}" for name, ids in named)
    return lines


def _confusion_lines(confusion: Mapping[tuple[str, str], int]) -> list[str]:
    width = max(len(s) for s in CONFUSION_SYSTEM_STATUSES)
    header = "".join(f"{s:>{width + 2}}" for s in CONFUSION_SYSTEM_STATUSES)
    lines = ["Status confusion (gold rows, system columns):"]
    lines.append(f"  {'':<14}{header}")
    for gold in CONFUSION_GOLD_STATUSES:
        cells = "".join(
            f"{confusion.get((gold, system), 0):>{width + 2}}"
            for system in CONFUSION_SYSTEM_STATUSES
        )
        lines.append(f"  {gold:<14}{cells}")
    return lines


def format_report(report: GoldReport) -> str:
    lines = [
        f"Gold eval: {report.correct}/{report.total} correct"
        + f" ({report.share_correct:.0%})",
        "Gates:",
    ]
    lines.extend(_gate_line(gate) for gate in report.gates)
    lines.append(f"Answer rate: {_rate(report.answer_rate)}")
    lines.append(f"False-refusal rate: {_rate(report.false_refusal_rate)}")
    lines.extend(_confusion_lines(report.confusion))
    lines.extend(_tier_lines(report.tiers))
    reading = (
        "n/a" if report.reading_match is None else f"{report.reading_match:.0%}"
    )
    missed = _ids(report.reading_missed_ids)
    lines.append(f"Reading match: {reading}; missed on: {missed}")
    lines.append(f"Unanswered: {_ids(report.unanswered_ids)}")
    lines.append("Proven outside the eval:")
    lines.extend(f"  {line}" for line in report.proven_outside)
    return "\n".join(lines)
