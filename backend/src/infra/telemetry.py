"""Traces and logs of a command's run, sent to an OpenTelemetry collector.

Off unless OTEL_EXPORTER_OTLP_ENDPOINT is set. The adapters open the spans,
so domain/ and application/ stay free of it; the Anthropic SDK opens its own,
with the model and the tokens. No span carries a prompt, a reply, a source's
text or a key. The logs are the console's, which quote short pieces of a
source and of a reply.
"""

import logging
from collections.abc import Generator
from contextlib import contextmanager
from typing import Final

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
    OTLPSpanExporter,
)
from opentelemetry.instrumentation.logging.handler import LoggingHandler
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from src.config import settings

_TIMEOUT_S: Final = 5.0


@contextmanager
def telemetry(service: str) -> Generator[None]:
    """Export what runs inside, and send the last of it before returning."""
    endpoint = settings.otel_exporter_otlp_endpoint.rstrip("/")
    if not endpoint:
        yield
        return
    resource = Resource.create({"service.name": service})
    tracers = TracerProvider(resource=resource)
    tracers.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(f"{endpoint}/v1/traces", timeout=_TIMEOUT_S)
        )
    )
    loggers = LoggerProvider(resource=resource)
    loggers.add_log_record_processor(
        BatchLogRecordProcessor(
            OTLPLogExporter(f"{endpoint}/v1/logs", timeout=_TIMEOUT_S)
        )
    )
    trace.set_tracer_provider(tracers)
    handler = LoggingHandler(logger_provider=loggers)
    # Its own failures would join the queue it cannot send.
    handler.addFilter(lambda r: not r.name.startswith("opentelemetry."))
    logging.getLogger().addHandler(handler)
    try:
        yield
    finally:
        logging.getLogger().removeHandler(handler)
        tracers.shutdown()
        loggers.shutdown()
