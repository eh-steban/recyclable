"""The spans the ingestion adapters open, and that nothing is sent unset."""

import io
import json
import logging
import urllib.error
import urllib.request
from collections.abc import Generator
from email.message import Message

import anthropic
import httpx2
import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from opentelemetry.trace import StatusCode

from src.config import settings
from src.domain.ingestion.jev import JevQuestion, JevUnavailable
from src.domain.ingestion.model_choice import OPUS_MODEL_ID
from src.infra.external.extraction_client import ModelCall, anthropic_complete
from src.infra.external.jev_client import TypesafeJevClient
from src.infra.telemetry import telemetry


@pytest.fixture(scope="module")
def exporter() -> Generator[InMemorySpanExporter]:
    """The process takes one provider, once, so the module shares it."""
    kept = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(kept))
    trace.set_tracer_provider(provider)
    yield kept
    provider.shutdown()


@pytest.fixture()
def spans(exporter: InMemorySpanExporter) -> InMemorySpanExporter:
    exporter.clear()
    return exporter


def test_a_model_call_records_its_model_and_tokens_but_no_text(
    spans: InMemorySpanExporter,
) -> None:
    """The SDK's own span, which its defaults keep free of content."""
    reply: dict[str, object] = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": OPUS_MODEL_ID,
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {"input_tokens": 1200, "output_tokens": 1},
    }
    events: list[dict[str, object]] = [
        {"type": "message_start", "message": reply},
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "text", "text": ""},
        },
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": "the reply"},
        },
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": 340},
        },
        {"type": "message_stop"},
    ]
    body = "".join(
        f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events
    )
    sdk = anthropic.Anthropic(
        api_key="secret-key",
        http_client=httpx2.Client(
            transport=httpx2.MockTransport(
                lambda _request: httpx2.Response(
                    200,
                    text=body,
                    headers={"content-type": "text/event-stream"},
                )
            )
        ),
    )

    text = anthropic_complete(sdk)(
        ModelCall(
            model=OPUS_MODEL_ID,
            system="the prompt",
            user="the source text",
            max_tokens=100,
        )
    )

    assert text == "the reply"
    [span] = spans.get_finished_spans()
    assert span.attributes is not None
    assert span.attributes["gen_ai.request.model"] == OPUS_MODEL_ID
    assert span.attributes["gen_ai.usage.output_tokens"] == 340
    exported = span.to_json()
    for private in ("the prompt", "the source text", "the reply", "secret-key"):
        assert private not in exported


def test_a_jev_question_is_a_span_without_the_key(
    spans: InMemorySpanExporter,
) -> None:
    reply = {
        "answers": {"same": {"choice": "yes", "probabilities": {"yes": 1.0}}}
    }
    client = TypesafeJevClient(
        "secret-key", send=lambda _request, _timeout: json.dumps(reply).encode()
    )

    _ = client.ask(
        {"passage": "Cans"},
        {
            "same": JevQuestion(
                task="Same?", options={"yes": "it is", "no": "it is not"}
            )
        },
    )

    [span] = spans.get_finished_spans()
    assert span.name == "ask_jev"
    assert span.attributes is not None
    assert span.attributes["jev.questions"] == 1
    assert "secret-key" not in span.to_json()


def test_a_jev_error_marks_the_span_without_its_text(
    spans: InMemorySpanExporter,
) -> None:
    def refuse(request: urllib.request.Request, _timeout: float) -> bytes:
        raise urllib.error.HTTPError(
            request.full_url, 422, "", Message(), io.BytesIO(b"the passage")
        )

    with pytest.raises(JevUnavailable):
        _ = TypesafeJevClient("secret-key", send=refuse).ask(
            {"passage": "the passage"},
            {
                "same": JevQuestion(
                    task="Same?", options={"yes": "it is", "no": "it is not"}
                )
            },
        )

    [span] = spans.get_finished_spans()
    assert span.status.status_code is StatusCode.ERROR
    assert "the passage" not in span.to_json()


def test_nothing_is_set_up_without_a_collector(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "otel_exporter_otlp_endpoint", "")
    handlers = list(logging.getLogger().handlers)

    with telemetry("recyclable-test"):
        assert logging.getLogger().handlers == handlers
