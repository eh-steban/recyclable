"""Maps today's POST /ask wire to a SystemAnswer for the gold baseline.

Today's system answers from one Denver rule (the deciding layer is
always `local`), and its wire carries no date and no stated reading.
"""

from dataclasses import dataclass
from typing import cast

import httpx
from fastapi import FastAPI

from tests.regression.gold_scoring import SystemAnswer, SystemLayer
from tests.regression.gold_set import GoldQuestion

# `unknown` covers every NoEvaluation, NotCovered and Conflicted answer
# (src/application/mappers/domain_to_wire.py), so it reads as a refusal.
_STATUS_BY_SHORT_ANSWER = {
    "yes": "accepted",
    "no": "rejected",
    "conditional": "conditional",
}
_REFUSED_SHORT_ANSWER = "unknown"


@dataclass(frozen=True)
class RecordedFailure:
    question_id: str
    status_code: int | None
    error: str


@dataclass(frozen=True)
class BaselineOutcome:
    question_id: str
    answer: SystemAnswer | None
    failure: RecordedFailure | None


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        items = cast(list[object], value)
        return [s for s in items if isinstance(s, str) and s.strip()]
    return []


def _layers(citations: object) -> tuple[SystemLayer, ...]:
    if not isinstance(citations, list):
        return ()
    layers: list[SystemLayer] = []
    for item in cast(list[object], citations):
        if not isinstance(item, dict):
            continue
        citation = cast(dict[str, object], item)
        quote = citation.get("quote")
        url = citation.get("url")
        layers.append(
            SystemLayer(
                layer="local",
                quote=quote if isinstance(quote, str) else None,
                source=url if isinstance(url, str) else None,
                date_label=None,
                date=None,
            )
        )
    return tuple(layers)


def map_ask_response(status_code: int, body: object) -> SystemAnswer | None:
    """Return the SystemAnswer a 200 Answer body states, else None."""
    if status_code != 200 or not isinstance(body, dict):
        return None
    wire = cast(dict[str, object], body)
    short_answer = wire.get("short_answer")
    refused = short_answer == _REFUSED_SHORT_ANSWER
    status = (
        _STATUS_BY_SHORT_ANSWER.get(short_answer)
        if isinstance(short_answer, str)
        else None
    )
    if status is None and not refused:
        return None
    action = [
        *_strings(wire.get("recommended_action")),
        *_strings(wire.get("preparation_steps")),
    ]
    do_not = _strings(wire.get("do_not_do"))
    return SystemAnswer(
        refused=refused,
        accepted_status=status,
        deciding_layer=None if refused else "local",
        layers=_layers(wire.get("citations")),
        action_text=" ".join(action) if action else None,
        material=None,
        qualifier=None,
        do_not_text=" ".join(do_not) if do_not else None,
    )


def _failed(
    question: GoldQuestion, status_code: int | None, error: str
) -> BaselineOutcome:
    return BaselineOutcome(
        question_id=question.id,
        answer=None,
        failure=RecordedFailure(
            question_id=question.id, status_code=status_code, error=error
        ),
    )


def baseline_client(app: FastAPI) -> httpx.AsyncClient:
    """An in-process client whose app exceptions arrive as 500 responses.

    The ASGITransport default re-raises an exception from the app, which
    would escape post_question and abort the whole run (TR-06).
    """
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://testserver",
    )


async def post_question(
    client: httpx.AsyncClient, question: GoldQuestion
) -> BaselineOutcome:
    """Any other exception propagates.

    Use baseline_client so app exceptions arrive as 500s.
    """
    try:
        response = await client.post(
            "/ask",
            json={"query": question.query, "location": question.location},
        )
    except httpx.HTTPError as exc:
        return _failed(question, None, f"{type(exc).__name__}: {exc}")
    if response.status_code != 200:
        return _failed(
            question, response.status_code, f"HTTP {response.status_code}"
        )
    try:
        body = cast(object, response.json())
    except ValueError as exc:
        return _failed(question, 200, f"{type(exc).__name__}: {exc}")
    answer = map_ask_response(response.status_code, body)
    if answer is None:
        return _failed(question, 200, "the body is not a readable Answer")
    return BaselineOutcome(question_id=question.id, answer=answer, failure=None)
