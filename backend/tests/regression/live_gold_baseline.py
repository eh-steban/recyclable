"""Live baseline: today's POST /ask scored against the Colorado gold set.

Run: docker compose exec -e ANTHROPIC_API_KEY app-backend \
    pytest tests/regression/live_gold_baseline.py -s

Prints the share correct, each gate's result, and the reading match. A
missed gate is the baseline measurement, not a test failure.
"""

import os

import pytest

from src.main import app
from tests.regression.gold_baseline import baseline_client, post_question
from tests.regression.gold_scoring import SystemAnswer, format_report, score_run
from tests.regression.gold_set import load_gold_set

# Not collected by a plain pytest run: name this file to run it.
if not os.environ.get("ANTHROPIC_API_KEY"):
    raise RuntimeError(
        "live gold baseline makes billable Sonnet + Haiku calls: "
        + "set ANTHROPIC_API_KEY"
    )


@pytest.mark.usefixtures("regression_db_session")
async def test_gold_baseline_scores_every_question() -> None:
    gold_set = load_gold_set()
    answers: dict[str, SystemAnswer | None] = {}
    async with baseline_client(app) as client:
        for question in gold_set.questions:
            outcome = await post_question(client, question)
            answers[question.id] = outcome.answer
            if outcome.failure is not None:
                print(
                    f"FAILED {outcome.failure.question_id}: "
                    + f"status={outcome.failure.status_code} "
                    + f"error={outcome.failure.error}"
                )

    report = score_run(gold_set.questions, answers)
    print(format_report(report))

    assert report.total == len(gold_set.questions)
    assert set(answers) == {q.id for q in gold_set.questions}
