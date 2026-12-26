"""The Jev adapter, against a stubbed HTTP layer."""

import http.client
import io
import json
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping

import pytest

from src.domain.ingestion.jev import JevQuestion, JevUnavailable
from src.infra.external.jev_client import JEV_MODEL, TypesafeJevClient

_SAME = JevQuestion(
    task="Does the passage say the same as the rule?",
    options={"yes": "it says the same", "no": "it does not"},
    guidance="Judge only the passage.",
)

type _Send = Callable[[urllib.request.Request, float], bytes]


def _replying(
    body: Mapping[str, object], sent: list[dict[str, object]]
) -> _Send:
    def send(request: urllib.request.Request, _timeout: float) -> bytes:
        data = request.data
        assert isinstance(data, bytes)
        assert request.get_header("Authorization") == "Bearer key"
        sent.append(json.loads(data))
        return json.dumps(body).encode()

    return send


def _client(send: _Send) -> TypesafeJevClient:
    return TypesafeJevClient("key", send=send, sleep=lambda _s: None)


def test_a_question_goes_out_typed_and_comes_back_parsed() -> None:
    sent: list[dict[str, object]] = []
    reply = {
        "answers": {
            "same_meaning": {
                "type": "choice",
                "choice": "yes",
                "confidence": 0.4,
                "probabilities": {"yes": 0.91, "no": 0.09},
            }
        }
    }

    answers = _client(_replying(reply, sent)).ask(
        {"passage": "Aluminum beverage cans"}, {"same_meaning": _SAME}
    )

    [payload] = sent
    assert payload["model"] == "jev-1.13.0" == JEV_MODEL
    assert payload["state"] == {"passage": "Aluminum beverage cans"}
    assert payload["questions"] == {
        "same_meaning": {
            "type": "choice",
            "instructions": {
                "task": "Does the passage say the same as the rule?",
                "guidance": "Judge only the passage.",
            },
            "criteria": {"yes": "it says the same", "no": "it does not"},
        }
    }
    answer = answers["same_meaning"]
    assert answer.choice == "yes"
    assert answer.probability == 0.91
    assert answer.distribution == {"yes": 0.91, "no": 0.09}


def test_a_reply_missing_a_question_is_a_lasting_failure() -> None:
    reply: dict[str, object] = {"answers": {}}

    with pytest.raises(JevUnavailable) as raised:
        _ = _client(_replying(reply, [])).ask(
            {"passage": "x"}, {"same_meaning": _SAME}
        )

    assert raised.value.transient is False


def _http_error(code: int) -> _Send:
    def send(request: urllib.request.Request, _timeout: float) -> bytes:
        raise urllib.error.HTTPError(
            request.full_url,
            code,
            "error",
            http.client.HTTPMessage(),
            io.BytesIO(b'{"error": "nope"}'),
        )

    return send


def test_a_refused_request_is_a_lasting_failure_tried_once() -> None:
    with pytest.raises(JevUnavailable, match="HTTP 401") as raised:
        _ = _client(_http_error(401)).ask({"passage": "x"}, {"q": _SAME})

    assert raised.value.transient is False


def test_a_server_error_is_temporary() -> None:
    with pytest.raises(JevUnavailable, match="HTTP 503") as raised:
        _ = _client(_http_error(503)).ask({"passage": "x"}, {"q": _SAME})

    assert raised.value.transient is True


def test_a_rate_limit_is_temporary() -> None:
    with pytest.raises(JevUnavailable, match="HTTP 429") as raised:
        _ = _client(_http_error(429)).ask({"passage": "x"}, {"q": _SAME})

    assert raised.value.transient is True


def test_a_reply_that_is_not_json_is_a_lasting_failure() -> None:
    with pytest.raises(JevUnavailable, match="not JSON") as raised:
        _ = _client(lambda _r, _t: b"not json").ask(
            {"passage": "x"}, {"q": _SAME}
        )

    assert raised.value.transient is False


@pytest.mark.parametrize(
    "answer",
    [
        {"choice": "yes", "probabilities": {"no": 0.9}},
        {"choice": "yes", "probabilities": {"yes": 1.5, "no": 0.1}},
    ],
    ids=["choice-without-probability", "probability-over-one"],
)
def test_an_unreadable_answer_is_a_lasting_failure(
    answer: dict[str, object],
) -> None:
    reply = {"answers": {"q": answer}}

    with pytest.raises(JevUnavailable, match="unreadable answer") as raised:
        _ = _client(_replying(reply, [])).ask({"passage": "x"}, {"q": _SAME})

    assert raised.value.transient is False


def test_a_dropped_connection_is_tried_once_more_then_reported() -> None:
    attempts: list[float] = []

    def drop(_request: urllib.request.Request, timeout: float) -> bytes:
        attempts.append(timeout)
        raise http.client.RemoteDisconnected("closed without response")

    with pytest.raises(JevUnavailable, match="connection failed") as raised:
        _ = _client(drop).ask({"passage": "x"}, {"q": _SAME})

    assert attempts == [20, 20]
    assert raised.value.transient is True


def test_one_dropped_connection_then_an_answer_succeeds() -> None:
    reply = json.dumps(
        {
            "answers": {
                "q": {"choice": "no", "probabilities": {"yes": 0.2, "no": 0.8}}
            }
        }
    ).encode()
    attempts: list[int] = []

    def flaky(_request: urllib.request.Request, _timeout: float) -> bytes:
        attempts.append(1)
        if len(attempts) == 1:
            raise urllib.error.URLError("connection reset")
        return reply

    answers = _client(flaky).ask({"passage": "x"}, {"q": _SAME})

    assert len(attempts) == 2
    assert answers["q"].choice == "no"
    assert answers["q"].probability == 0.8


def test_without_a_key_it_refuses_to_start() -> None:
    with pytest.raises(JevUnavailable, match="TYPESAFE_API_KEY") as raised:
        _ = TypesafeJevClient("  ")

    assert raised.value.transient is False
