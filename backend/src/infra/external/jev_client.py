"""TypesafeJevClient: the JevJudge adapter over TypeSafe's System One API.

A 429 or a 5xx is temporary, so a run waits it out (D41) instead of
failing.
"""

import http.client
import json
import logging
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from typing import Final, cast

from opentelemetry import trace
from opentelemetry.trace import StatusCode

from src.domain.ingestion.jev import JevAnswer, JevQuestion, JevUnavailable

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)

JEV_API_URL: Final = "https://api.typesafe.ai/v1/systemone"
# Pinned, not `jev-latest`: the threshold is calibrated to one model, and
# a read names the model that gave it.
JEV_MODEL: Final = "jev-1.13.0"
JEV_TIMEOUT_S: Final = 20.0
# One more try after a dropped connection, which the service does now and
# then.
RETRY_AFTER_S: Final = 2.0
_ERROR_DETAIL_CHARS: Final = 400

type Send = Callable[[urllib.request.Request, float], bytes]


def _urlopen(request: urllib.request.Request, timeout: float) -> bytes:
    opened = cast(
        http.client.HTTPResponse,
        urllib.request.urlopen(request, timeout=timeout),
    )
    with opened as response:
        return response.read()


def _is_transient(status: int) -> bool:
    return status == 429 or status >= 500


def _question(question: JevQuestion) -> dict[str, object]:
    # Jev never sees a question's id, so the instructions carry all it needs.
    instructions = {"task": question.task}
    if question.guidance:
        instructions["guidance"] = question.guidance
    return {
        "type": "choice",
        "instructions": instructions,
        "criteria": dict(question.options),
    }


def _answer(key: str, raw: object) -> JevAnswer:
    try:
        entry = cast(Mapping[str, object], raw)
        probabilities = cast(Mapping[str, object], entry["probabilities"])
        distribution = {
            str(option): float(cast(float, p))
            for option, p in probabilities.items()
        }
        choice = str(entry["choice"])
        return JevAnswer(
            choice=choice,
            probability=distribution[choice],
            distribution=distribution,
        )
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise JevUnavailable(f"unreadable answer to {key!r}: {exc!r}") from exc


def _answers(
    body: Mapping[str, object], questions: Mapping[str, JevQuestion]
) -> Mapping[str, JevAnswer]:
    try:
        raw = cast(Mapping[str, object], body["answers"])
        return {key: _answer(key, raw[key]) for key in questions}
    except (KeyError, TypeError) as exc:
        raise JevUnavailable(f"reply has no answer: {exc!r}") from exc


class TypesafeJevClient:
    _key: str
    _url: str
    _timeout: float
    _send: Send
    _sleep: Callable[[float], None]

    def __init__(
        self,
        api_key: str,
        *,
        url: str = JEV_API_URL,
        timeout: float = JEV_TIMEOUT_S,
        send: Send = _urlopen,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key.strip():
            raise JevUnavailable("TYPESAFE_API_KEY is not set")
        self._key = api_key.strip()
        self._url = url
        self._timeout = timeout
        self._send = send
        self._sleep = sleep

    @property
    def model(self) -> str:
        return JEV_MODEL

    # Jev's error text can echo the passage, so the span keeps only that it
    # failed.
    @tracer.start_as_current_span(
        "ask_jev", record_exception=False, set_status_on_exception=False
    )
    def ask(
        self, state: Mapping[str, str], questions: Mapping[str, JevQuestion]
    ) -> Mapping[str, JevAnswer]:
        payload = {
            "model": JEV_MODEL,
            "state": dict(state),
            "questions": {k: _question(q) for k, q in questions.items()},
        }
        span = trace.get_current_span()
        span.set_attributes(
            {"jev.model": JEV_MODEL, "jev.questions": len(questions)}
        )
        started = time.monotonic()
        try:
            answers = _answers(self._post(payload), questions)
        except JevUnavailable:
            span.set_status(StatusCode.ERROR)
            raise
        logger.info(
            "jev: asked questions=%d duration_s=%.1f",
            len(questions),
            time.monotonic() - started,
        )
        return answers

    def _post(self, payload: Mapping[str, object]) -> Mapping[str, object]:
        try:
            return self._post_once(payload)
        except JevUnavailable as exc:
            if not exc.transient:
                raise
            logger.warning("jev: retrying once after: %s", exc)
            trace.get_current_span().set_attribute("jev.retried", True)
            self._sleep(RETRY_AFTER_S)
            return self._post_once(payload)

    def _post_once(self, payload: Mapping[str, object]) -> Mapping[str, object]:
        request = urllib.request.Request(
            self._url,
            data=json.dumps(payload).encode(),
            method="POST",
            headers={
                "Authorization": f"Bearer {self._key}",
                "Content-Type": "application/json",
            },
        )
        try:
            body = self._send(request, self._timeout)
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:_ERROR_DETAIL_CHARS].decode(
                "utf-8", errors="replace"
            )
            raise JevUnavailable(
                f"HTTP {exc.code}: {detail}",
                transient=_is_transient(exc.code),
            ) from exc
        except urllib.error.URLError as exc:
            raise JevUnavailable(
                f"cannot reach Jev: {exc.reason}", transient=True
            ) from exc
        except (http.client.HTTPException, OSError) as exc:
            # A dropped or timed-out connection.
            raise JevUnavailable(
                f"the connection failed: {exc!r}", transient=True
            ) from exc
        try:
            return cast(Mapping[str, object], json.loads(body))
        except ValueError as exc:
            raise JevUnavailable(f"reply is not JSON: {exc}") from exc
