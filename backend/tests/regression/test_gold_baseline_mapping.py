"""Offline tests of the /ask-to-SystemAnswer mapping and failure recording."""

import json

import httpx
from fastapi import FastAPI

from tests.regression.gold_baseline import (
    baseline_client,
    map_ask_response,
    post_question,
)
from tests.regression.gold_set import GoldQuestion

_DENVER_URL = "https://www.denvergov.org/recycle"


def _answer_body(
    short_answer: str,
    citations: list[dict[str, object]] | None = None,
    recommended_action: str = "",
    preparation_steps: list[str] | None = None,
    do_not_do: list[str] | None = None,
) -> dict[str, object]:
    return {
        "audit_record_id": "6f1c0d7e-0000-4000-8000-000000000001",
        "citations": citations if citations is not None else [],
        "clarifying_question": None,
        "confidence": "high",
        "do_not_do": do_not_do if do_not_do is not None else [],
        "dropoff_options": [],
        "jurisdiction": {
            "id": "6f1c0d7e-0000-4000-8000-000000000002",
            "name": "Denver",
        },
        "preparation_steps": (
            preparation_steps if preparation_steps is not None else []
        ),
        "recommended_action": recommended_action,
        "refusal_reason": None,
        "short_answer": short_answer,
    }


def _question(question_id: str = "aluminum-can-denver") -> GoldQuestion:
    return GoldQuestion(
        id=question_id,
        case_type="accepted",
        verified=True,
        query="aluminum can",
        location="Denver",
        material="aluminum can",
        qualifier=None,
        provider=None,
        answer=None,
        refusal=True,
    )


def test_yes_answer_maps_to_accepted() -> None:
    answer = map_ask_response(200, _answer_body("yes"))

    assert answer is not None
    assert answer.refused is False
    assert answer.accepted_status == "accepted"


def test_no_answer_maps_to_rejected() -> None:
    answer = map_ask_response(200, _answer_body("no"))

    assert answer is not None
    assert answer.refused is False
    assert answer.accepted_status == "rejected"


def test_conditional_answer_maps_to_conditional() -> None:
    answer = map_ask_response(200, _answer_body("conditional"))

    assert answer is not None
    assert answer.refused is False
    assert answer.accepted_status == "conditional"


def test_unknown_answer_maps_to_refused_even_with_citations() -> None:
    body = _answer_body(
        "unknown",
        citations=[
            {"title": "Recycle", "url": _DENVER_URL, "quote": "Glass jars"}
        ],
    )

    answer = map_ask_response(200, body)

    assert answer is not None
    assert answer.refused is True
    assert answer.accepted_status is None
    assert answer.deciding_layer is None


def test_citations_map_to_local_layers_without_dates() -> None:
    body = _answer_body(
        "yes",
        citations=[
            {"title": "Recycle", "url": _DENVER_URL, "quote": "Glass jars"},
            {"title": "FAQ", "url": "https://www.denvergov.org/faq"},
        ],
    )

    answer = map_ask_response(200, body)

    assert answer is not None
    assert answer.deciding_layer == "local"
    first, second = answer.layers
    assert first.layer == "local"
    assert first.quote == "Glass jars"
    assert first.source == _DENVER_URL
    assert first.date is None
    assert first.date_label is None
    assert second.quote is None
    assert second.source == "https://www.denvergov.org/faq"


def test_stated_reading_is_absent() -> None:
    answer = map_ask_response(200, _answer_body("yes"))

    assert answer is not None
    assert answer.material is None
    assert answer.qualifier is None


def test_do_not_do_maps_to_do_not_text() -> None:
    body = _answer_body(
        "no",
        recommended_action="Put it in the black trash cart.",
        preparation_steps=["Empty it."],
        do_not_do=["Do not bag your recycling."],
    )

    answer = map_ask_response(200, body)

    assert answer is not None
    assert answer.action_text is not None
    assert "black trash cart" in answer.action_text
    assert "Empty it." in answer.action_text
    assert "Do not bag your recycling." not in answer.action_text
    assert answer.do_not_text == "Do not bag your recycling."


async def test_poster_sends_query_and_location_and_maps_the_answer() -> None:
    sent: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=_answer_body("yes"))

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://testserver"
    ) as client:
        outcome = await post_question(client, _question("aluminum-can-denver"))

    assert sent == [{"query": "aluminum can", "location": "Denver"}]
    assert outcome.question_id == "aluminum-can-denver"
    assert outcome.failure is None
    assert outcome.answer is not None
    assert outcome.answer.accepted_status == "accepted"


async def test_500_response_records_the_status_and_yields_no_answer() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "internal_error"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://testserver"
    ) as client:
        outcome = await post_question(client, _question("soup-can-denver"))

    assert outcome.answer is None
    assert outcome.failure is not None
    assert outcome.failure.question_id == "soup-can-denver"
    assert outcome.failure.status_code == 500


def _raise_database_down() -> None:
    raise RuntimeError("database is down")


async def test_app_exception_records_a_500_and_yields_no_answer() -> None:
    raising_app = FastAPI()
    raising_app.add_api_route("/ask", _raise_database_down, methods=["POST"])

    async with baseline_client(raising_app) as client:
        outcome = await post_question(client, _question("battery-denver"))

    assert outcome.answer is None
    assert outcome.failure is not None
    assert outcome.failure.question_id == "battery-denver"
    assert outcome.failure.status_code == 500


async def test_raising_transport_records_the_exception() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://testserver"
    ) as client:
        outcome = await post_question(client, _question("candle-denver"))

    assert outcome.answer is None
    assert outcome.failure is not None
    assert outcome.failure.status_code is None
    assert "ConnectError" in outcome.failure.error
