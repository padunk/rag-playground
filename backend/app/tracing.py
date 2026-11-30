"""OpenTelemetry tracing for the RAG pipeline (exported to Phoenix).

Tracing is strictly best-effort: with no endpoint configured the tracer is a no-op, and any
setup/export failure is logged and swallowed so queries are always served.
"""

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.trace import Span, Status, StatusCode

logger = logging.getLogger(__name__)

_TRACER_NAME = "rag-playground"
_configured = False


def setup_tracing() -> bool:
    """Install an OTLP/HTTP exporter if PHOENIX_COLLECTOR_ENDPOINT (or OTEL_EXPORTER_OTLP_ENDPOINT) is set."""
    global _configured
    endpoint = os.environ.get("PHOENIX_COLLECTOR_ENDPOINT") or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if _configured or not endpoint:
        return False
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(
            resource=Resource.create({"service.name": "rag-playground-backend", "openinference.project.name": "rag-playground"})
        )
        # Phoenix serves OTLP/HTTP traces at <endpoint>/v1/traces.
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint.rstrip("/") + "/v1/traces")))
        trace.set_tracer_provider(provider)
        _configured = True
        logger.info("Tracing enabled, exporting to %s", endpoint)
        return True
    except Exception:
        logger.exception("Tracing setup failed; continuing without tracing")
        return False


def tracer() -> trace.Tracer:
    return trace.get_tracer(_TRACER_NAME)


def start_root(name: str, **attrs: object) -> tuple[Span, Context]:
    """Start a span without attaching it (safe across async-generator yields)."""
    span = tracer().start_span(name, attributes=_clean(attrs))
    return span, trace.set_span_in_context(span)


@contextmanager
def stage(name: str, parent: Context | None = None, **attrs: object) -> Iterator[Span]:
    """A child span; records exceptions and marks the span errored, then re-raises."""
    with tracer().start_as_current_span(
        name, context=parent, attributes=_clean(attrs), record_exception=True, set_status_on_exception=True
    ) as span:
        yield span


def set_attrs(span: Span, **attrs: object) -> None:
    for k, v in _clean(attrs).items():
        span.set_attribute(k, v)


def fail(span: Span, message: str) -> None:
    span.set_status(Status(StatusCode.ERROR, message))


def _clean(attrs: dict[str, object]) -> dict:
    return {k: v for k, v in attrs.items() if isinstance(v, (str, bool, int, float))}
