import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import app.routes_ask as routes_ask
import app.tracing as tracing
from app.llm import LLMError
from tests.test_ask import BODY, KEY, indexed, parse, stub  # noqa: F401  (fixtures)


@pytest.fixture
def spans(monkeypatch):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tr = provider.get_tracer("test")
    monkeypatch.setattr(tracing, "tracer", lambda: tr)
    monkeypatch.setattr(routes_ask, "tracer", lambda: tr)
    return exporter


def by_name(exporter):
    return {s.name: s for s in exporter.get_finished_spans()}


def test_query_emits_a_stage_by_stage_trace(indexed, spans):
    indexed.post("/api/ask", json={**BODY, "multi_query": True})
    s = by_name(spans)
    assert set(s) == {"rag.query", "query.translate", "retrieval", "generation"}
    root = s["rag.query"]
    assert {s[n].context.trace_id for n in s} == {root.context.trace_id}
    assert all(s[n].parent.span_id == root.context.span_id for n in s if n != "rag.query")
    assert root.attributes["rag.k"] == 2 and "llm.model_name" not in root.attributes
    assert root.attributes["openinference.span.kind"] == "CHAIN"
    assert s["generation"].attributes["llm.model_name"] == "m" and s["generation"].attributes["openinference.span.kind"] == "LLM"
    assert s["retrieval"].attributes["openinference.span.kind"] == "RETRIEVER"
    assert s["query.translate"].attributes["rag.query_count"] == 3
    assert {"rag.embed_ms", "rag.search_ms", "rag.raw_hits"} <= set(s["retrieval"].attributes)
    assert s["generation"].attributes["rag.answer_chars"] == len("The Saturn V [1]")
    assert "rag.first_token_ms" in s["generation"].attributes


def test_spans_never_contain_the_api_key(indexed, spans, stub):
    stub.fail = RuntimeError(f"boom with {KEY}")
    indexed.post("/api/ask", json=BODY)
    dump = repr([(s.name, dict(s.attributes), s.status, [e.attributes for e in s.events]) for s in spans.get_finished_spans()])
    assert KEY not in dump
    assert by_name(spans)["generation"].status.status_code.name == "ERROR"


def test_provider_error_marks_generation_and_root_failed(indexed, spans, stub):
    stub.fail = LLMError("bad_key", "nope")
    indexed.post("/api/ask", json=BODY)
    s = by_name(spans)
    assert s["generation"].status.description == "bad_key" and s["rag.query"].status.description == "bad_key"


def test_setup_is_a_noop_without_endpoint_and_never_raises(monkeypatch):
    monkeypatch.delenv("PHOENIX_COLLECTOR_ENDPOINT", raising=False)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert tracing.setup_tracing() is False


def test_setup_failure_is_swallowed(monkeypatch):
    monkeypatch.setenv("PHOENIX_COLLECTOR_ENDPOINT", "http://x:6006")
    monkeypatch.setattr(tracing, "_configured", False)
    import opentelemetry.sdk.trace as sdk

    monkeypatch.setattr(sdk, "TracerProvider", lambda **kw: (_ for _ in ()).throw(RuntimeError("boom")))
    assert tracing.setup_tracing() is False
