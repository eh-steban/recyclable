"""The Colorado gold set scored against the `check_item` MCP lookup.

Run: docker compose exec app-backend \
    pytest tests/regression/test_lookup_gold_eval.py -v -s

Reads the database DATABASE_URL names, which must hold the approved
rules and the "soiled gift box" analogy (Task 3.7). Calls no model.
Prints the gold-set report; a missed gate is recorded, not a test
failure (D65).
"""

from typing import cast

from src.api.deps import get_place_directory
from src.api.rate_limit import RATE_LIMIT
from src.main import create_app
from tests.regression.gold_scoring import SystemAnswer, format_report, score_run
from tests.regression.gold_set import load_gold_set
from tests.regression.lookup_gold import map_check_item
from tests.utils.mcp_client import mcp_session


async def test_lookup_gold_scores_every_question() -> None:
    gold_set = load_gold_set()
    directory = get_place_directory()
    answers: dict[str, SystemAnswer | None] = {}
    questions = gold_set.questions
    # One client per batch, under the tool's per-caller rate limit.
    for start in range(0, len(questions), RATE_LIMIT):
        async with mcp_session(create_app(admin_enabled=False)) as session:
            for question in questions[start : start + RATE_LIMIT]:
                arguments = {
                    "item": question.query,
                    "location": question.location,
                }
                if question.provider is not None:
                    arguments["provider"] = question.provider
                result = await session.call_tool("check_item", arguments)
                content = cast(
                    dict[str, object], result.structuredContent or {}
                )
                if result.isError:
                    print(f"FAILED {question.id}: {content}")
                    answers[question.id] = None
                    continue
                answers[question.id] = map_check_item(
                    content, location=question.location, directory=directory
                )

    report = score_run(gold_set.questions, answers)
    print(format_report(report))

    assert report.total == len(gold_set.questions)
    assert set(answers) == {q.id for q in gold_set.questions}
