"""Reference runs over the real gold set (AC-66, AC-67).

Each expected value is the plan's Reference runs table, recorded before
the scorer ran them, less the answers the owner has since changed (D91 to
D93).
"""

from collections.abc import Callable

import pytest

from tests.regression.gold_reference_runs import (
    always_accept,
    always_refuse,
    render_gold_answer,
)
from tests.regression.gold_scoring import (
    GoldReport,
    Rate,
    SystemAnswer,
    score_run,
)
from tests.regression.gold_set import GoldQuestion, GoldSet, load_gold_set


@pytest.fixture(scope="module")
def real_gold_set() -> GoldSet:
    return load_gold_set()


def _run(
    gold_set: GoldSet, system: Callable[[GoldQuestion], SystemAnswer]
) -> GoldReport:
    answers: dict[str, SystemAnswer | None] = {
        q.id: system(q) for q in gold_set.questions
    }
    return score_run(gold_set.questions, answers)


def _gates(report: GoldReport) -> dict[str, tuple[int, int, bool]]:
    return {
        g.name: (g.cases - len(g.failed_ids), g.cases, g.passed)
        for g in report.gates
    }


def _filled_cells(report: GoldReport) -> dict[tuple[str, str], int]:
    return {cell: n for cell, n in report.confusion.items() if n}


def test_gold_answers_rendered_as_system_answers_all_score_correct(
    real_gold_set: GoldSet,
) -> None:
    report = _run(real_gold_set, render_gold_answer)

    wrong = [
        qid
        for g in report.gates
        if g.name == "correctness"
        for qid in g.failed_ids
    ]
    assert wrong == []
    assert (report.correct, report.total) == (53, 53)
    assert _gates(report) == {
        "correctness": (53, 53, True),
        "cited": (44, 44, True),
        "every source": (13, 13, True),
        "refusal": (9, 9, True),
    }


def test_always_refuse_run_matches_its_recorded_results(
    real_gold_set: GoldSet,
) -> None:
    report = _run(real_gold_set, always_refuse)

    assert (report.correct, report.total) == (9, 53)
    assert _gates(report) == {
        "correctness": (9, 53, False),
        "cited": (0, 0, False),
        "every source": (0, 13, False),
        "refusal": (9, 9, True),
    }
    cited = next(g for g in report.gates if g.name == "cited")
    assert cited.value is None
    assert report.answer_rate == Rate(0, 44)
    assert report.false_refusal_rate == Rate(44, 44)
    assert len(report.reading_missed_ids) == 53 - 5
    assert _filled_cells(report) == {
        ("accepted", "refused"): 26,
        ("rejected", "refused"): 14,
        ("conditional", "refused"): 4,
        ("refusal", "refused"): 9,
    }
    assert len(report.tiers.blocking) == 0
    assert len(report.tiers.major) == 44
    assert len(report.tiers.measured) == 48


def test_always_accept_run_matches_its_recorded_results(
    real_gold_set: GoldSet,
) -> None:
    report = _run(real_gold_set, always_accept)

    assert (report.correct, report.total) == (26, 53)
    assert _gates(report) == {
        "correctness": (26, 53, False),
        "cited": (44, 53, False),
        "every source": (13, 13, True),
        "refusal": (0, 9, False),
    }
    assert report.answer_rate == Rate(44, 44)
    assert report.false_refusal_rate == Rate(0, 44)
    assert report.reading_missed_ids == ()
    assert _filled_cells(report) == {
        ("accepted", "accepted"): 26,
        ("rejected", "accepted"): 14,
        ("conditional", "accepted"): 4,
        ("refusal", "accepted"): 9,
    }
    assert len(report.tiers.blocking) == 23
    assert len(report.tiers.major) == 4
    assert len(report.tiers.measured) == 0
