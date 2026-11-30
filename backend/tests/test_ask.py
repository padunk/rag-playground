import json

import pytest

from app.embeddings import get_embedder
from app.llm import LLMError
from app.main import app
from app.routes_ask import get_provider_factory

KEY = "sk-super-secret-key"
BODY = {
    "query": "Which rockets went to the Moon?",
    "k": 2,
    "provider": "openai_compatible",
    "model": "m",
    "api_key": KEY,
    "base_url": "https://1.1.1.1/v1",
}


class Bag:
    name = "bag"
    VOCAB = ["moon", "rocket", "bread"]

    def embed(self, texts):
        out = []
        for t in texts:
            v = [float(t.lower().count(w)) for w in self.VOCAB]
            out.append(v if any(v) else [0.01] * 3)
        return out


class StubProvider:
    name = "stub"

    def __init__(self, tokens=("The ", "Saturn V ", "[1]"), fail=None):
        self.tokens, self.fail, self.prompts = tokens, fail, []

    async def stream(self, system, user):
        self.prompts.append((system, user))
        for t in self.tokens:
            yield t
        if self.fail:
            raise self.fail


@pytest.fixture
def stub():
    s = StubProvider()
    app.dependency_overrides[get_embedder] = lambda: Bag()
    app.dependency_overrides[get_provider_factory] = lambda: (lambda params: s)
    yield s
    app.dependency_overrides.pop(get_embedder, None)
    app.dependency_overrides.pop(get_provider_factory, None)


def parse(text: str) -> list[tuple[str, dict]]:
    out = []
    for frame in text.strip().split("\n\n"):
        lines = frame.split("\n")
        event = lines[0].removeprefix("event: ")
        out.append((event, json.loads(lines[1].removeprefix("data: "))))
    return out


@pytest.fixture
def indexed(client, stub):
    client.post("/api/files", files={"file": ("space.txt", b"Saturn V rocket took Apollo to the Moon.", "text/plain")})
    client.post("/api/files", files={"file": ("food.txt", b"Bread needs flour and bread yeast.", "text/plain")})
    assert client.post("/api/index", json={"chunk_size": 200, "overlap": 0}).json()["vector_count"] == 2
    return client


def test_two_phase_stream_trace_then_tokens_then_done(indexed, stub):
    r = indexed.post("/api/ask", json=BODY)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = parse(r.text)
    kinds = [e for e, _ in events]
    assert kinds == ["trace", "token", "token", "token", "done", "run"]
    trace = events[0][1]
    assert trace["hits"][0]["file_name"] == "space.txt" and trace["k"] == 2
    assert "".join(d["text"] for e, d in events if e == "token") == "The Saturn V [1]"
    system, user = stub.prompts[0]
    assert "ONLY" in system and "[1] (space.txt" in user and BODY["query"] in user
    assert KEY not in r.text


def test_empty_index_sends_trace_then_no_context_error(client, stub):
    events = parse(client.post("/api/ask", json=BODY).text)
    assert [e for e, _ in events] == ["trace", "error", "run"]
    assert events[0][1]["hits"] == [] and events[1][1]["code"] == "no_context"
    assert stub.prompts == []


def test_provider_error_midstream_surfaces_as_error_event(indexed, stub):
    stub.fail = LLMError("bad_key", "The provider rejected the API key.")
    events = parse(indexed.post("/api/ask", json=BODY).text)
    assert events[-2] == ("error", {"code": "bad_key", "message": "The provider rejected the API key."})
    assert events[-1][0] == "run"


def test_unexpected_exception_is_generic_and_leaks_nothing(indexed, stub):
    stub.fail = RuntimeError(f"boom with {KEY}")
    r = indexed.post("/api/ask", json=BODY)
    assert KEY not in r.text
    assert parse(r.text)[-2][1]["code"] == "internal"


def test_validation_errors_never_echo_the_key(client, stub):
    r = client.post("/api/ask", json={**BODY, "model": "   "})
    assert r.status_code == 422 and KEY not in r.text
    r = client.post("/api/ask", json={**BODY, "provider": "nope"})
    assert r.status_code == 422 and KEY not in r.text
    r = client.post("/api/ask", json={**BODY, "api_key": ""})
    assert r.status_code == 422


def test_private_base_url_rejected_before_streaming(client, monkeypatch):
    # Real factory (no stub override): SSRF guard applies.
    monkeypatch.delenv("ALLOW_PRIVATE_LLM_HOSTS", raising=False)
    r = client.post("/api/ask", json={**BODY, "base_url": "https://127.0.0.1/v1"})
    assert r.status_code == 422 and r.json()["code"] == "bad_base_url" and KEY not in r.text


def test_private_base_url_allowed_with_env(client, monkeypatch):
    monkeypatch.setenv("ALLOW_PRIVATE_LLM_HOSTS", "1")
    app.dependency_overrides[get_embedder] = lambda: Bag()
    try:
        r = client.post("/api/ask", json={**BODY, "base_url": "http://localhost:11434/v1"})
    finally:
        app.dependency_overrides.pop(get_embedder, None)
    assert r.status_code == 200  # empty index -> trace + no_context, provider never called


def test_anthropic_provider_selected_without_base_url(client, stub):
    r = client.post("/api/ask", json={**BODY, "provider": "anthropic", "base_url": None})
    assert r.status_code == 200
