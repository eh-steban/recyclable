"""Live baseline: today's POST /ask scored against the Colorado gold set.

Run: docker compose exec -e ANTHROPIC_API_KEY app-backend \
    pytest tests/regression/test_live_gold_baseline.py -s

Prints the gold-set report (format_report). A missed gate is the
baseline measurement, not a test failure.
"""

import os

import httpx
import pytest

from src.main import app
from tests.regression.gold_baseline import baseline_client, post_question
from tests.regression.gold_scoring import SystemAnswer, format_report, score_run
from tests.regression.gold_set import load_gold_set

# Collected only when named on the command line (see conftest.py).
if not os.environ.get("ANTHROPIC_API_KEY"):
    raise RuntimeError(
        "live gold baseline makes billable Sonnet + Haiku calls: "
        + "set ANTHROPIC_API_KEY"
    )

# /ask turns a failed model call into an "unknown" answer, which scores as
# a refusal, so an unreachable API would pass as a run of refusals.
try:
    _reply = httpx.get(
        "https://api.anthropic.com/v1/models",
        headers={
            "x-api-key": os.environ["ANTHROPIC_API_KEY"],
            "anthropic-version": "2023-06-01",
        },
        timeout=15,
    )
except httpx.TransportError as exc:
    raise RuntimeError(f"cannot reach the Anthropic API: {exc}") from exc
if _reply.status_code != 200:
    raise RuntimeError(
        f"the Anthropic API answered {_reply.status_code}: check the key"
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
