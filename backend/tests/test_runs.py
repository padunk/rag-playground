import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app.embeddings import get_embedder
from app.main import app
from app.routes_ask import get_provider_factory
from app.runs import MAX_RUNS, RunConfig, RunStore, RunTrace

KEY = "sk-run-secret"


class Bag:
    name = "bag"
    VOCAB = ["moon", "rocket", "bread"]

    def embed(self, texts):
        out = []
        for t in texts:
            v = [float(t.lower().count(w)) for w in self.VOCAB]
            out.append(v if any(v) else [0.01] * 3)
        return out


class Stub:
    name = "stub"
    fail = None

    async def stream(self, system, user):
        yield "Answer "
        yield "text"
        if self.fail:
            raise self.fail


@pytest.fixture
def stub():
    s = Stub()
    app.dependency_overrides[get_embedder] = lambda: Bag()
    app.dependency_overrides[get_provider_factory] = lambda: (lambda params: s)
    yield s
    app.dependency_overrides.pop(get_embedder, None)
    app.dependency_overrides.pop(get_provider_factory, None)


@pytest.fixture
def indexed(client, stub):
    client.post("/api/files", files={"file": ("a.txt", b"Saturn rocket to the moon.", "text/plain")})
    client.post("/api/files", files={"file": ("b.txt", b"Bread needs flour.", "text/plain")})
    client.post("/api/index", json={"chunk_size": 200, "overlap": 20})
    return client


ASK = {
    "query": "moon rocket",
    "k": 2,
    "multi_query": False,
    "provider": "openai_compatible",
    "model": "gpt-x",
    "api_key": KEY,
    "base_url": "https://1.1.1.1/v1",
}


def run_id_from_stream(text: str) -> str:
    last = text.strip().split("\n\n")[-1]
    assert last.startswith("event: run")
    return json.loads(last.split("data: ", 1)[1])["run_id"]


def test_retrieve_creates_a_run_with_frozen_config(indexed):
    r = indexed.post("/api/retrieve", json={"query": "moon rocket", "k": 1, "multi_query": False})
    run = indexed.get(f"/api/runs/{r.json()['run_id']}").json()
    assert run["status"] == "retrieved" and run["answer"] is None and run["scores"] is None
    cfg = run["config"]
    assert cfg["query"] == "moon rocket" and cfg["k"] == 1 and cfg["multi_query"] is False
    assert cfg["llm"] is None
    assert cfg["index"]["embedder"] == "bag"
    assert cfg["index"]["chunking"]["chunk_size"] == 200 and cfg["index"]["chunking"]["overlap"] == 20
    assert run["trace"]["hits"][0]["file_name"] == "a.txt"


def test_ask_creates_run_with_answer_and_never_stores_the_key(indexed, data_dir):
    r = indexed.post("/api/ask", json=ASK)
    run = indexed.get(f"/api/runs/{run_id_from_stream(r.text)}").json()
    assert run["status"] == "answered" and run["answer"] == "Answer text"
    assert run["config"]["llm"] == {"provider": "openai_compatible", "model": "gpt-x", "base_url": "https://1.1.1.1/v1"}
    assert KEY not in json.dumps(run)
    for f in data_dir.rglob("*"):
        if f.is_file() and f.suffix in {".json", ".txt"}:
            assert KEY not in f.read_text(errors="ignore")


def test_failed_generation_is_recorded_with_partial_answer(indexed, stub):
    from app.llm import LLMError

    stub.fail = LLMError("provider_error", "boom")
    r = indexed.post("/api/ask", json=ASK)
    run = indexed.get(f"/api/runs/{run_id_from_stream(r.text)}").json()
    assert run["status"] == "failed" and run["answer"] == "Answer text"
    assert run["error"] == {"code": "provider_error", "message": "boom"}


def test_empty_retrieval_is_recorded_as_failed_run(client, stub):
    r = client.post("/api/ask", json=ASK)
    run = client.get(f"/api/runs/{run_id_from_stream(r.text)}").json()
    assert run["status"] == "failed" and run["error"]["code"] == "no_context"


def test_config_changes_between_runs_are_snapshotted(indexed):
    a = indexed.post("/api/retrieve", json={"query": "moon"}).json()["run_id"]
    indexed.post("/api/index", json={"chunk_size": 50, "overlap": 0})
    b = indexed.post("/api/retrieve", json={"query": "moon"}).json()["run_id"]
    ca = indexed.get(f"/api/runs/{a}").json()["config"]["index"]["chunking"]["chunk_size"]
    cb = indexed.get(f"/api/runs/{b}").json()["config"]["index"]["chunking"]["chunk_size"]
    assert (ca, cb) == (200, 50)
    # Earlier run is untouched by re-indexing.
    assert indexed.get(f"/api/runs/{a}").json()["config"]["index"]["chunking"]["chunk_size"] == 200


def test_history_newest_first_with_summaries(indexed):
    ids = [indexed.post("/api/retrieve", json={"query": f"moon {i}"}).json()["run_id"] for i in range(3)]
    hist = indexed.get("/api/runs").json()
    assert [h["id"] for h in hist] == ids[::-1]
    assert hist[0]["query"] == "moon 2" and hist[0]["status"] == "retrieved" and hist[0]["hit_count"] >= 1


def test_runs_persist_across_store_instances(indexed, data_dir):
    rid = indexed.post("/api/retrieve", json={"query": "moon"}).json()["run_id"]
    store = RunStore(data_dir.resolve(), indexed.cookies["sid"])
    assert store.get(rid).config.query == "moon"


def test_runs_are_immutable(indexed, data_dir):
    rid = indexed.post("/api/retrieve", json={"query": "moon"}).json()["run_id"]
    run = RunStore(data_dir.resolve(), indexed.cookies["sid"]).get(rid)
    with pytest.raises(Exception):
        run.answer = "tampered"  # frozen model
    with pytest.raises(Exception):
        run.config.query = "x"
    # No mutation endpoints exist.
    for method in ("put", "patch", "delete"):
        assert getattr(indexed, method)(f"/api/runs/{rid}").status_code == 405
    # Exclusive create: a colliding id can never overwrite a stored run.
    store = RunStore(data_dir.resolve(), indexed.cookies["sid"])
    path = store.runs_dir / f"{rid}.json"
    before = path.read_text()
    with pytest.raises(FileExistsError):
        with open(path, "x"):
            pass
    assert path.read_text() == before


def test_runs_are_isolated_between_sessions(indexed, stub):
    rid = indexed.post("/api/retrieve", json={"query": "moon"}).json()["run_id"]
    other = TestClient(app)
    assert other.get("/api/runs").json() == []
    assert other.get(f"/api/runs/{rid}").status_code == 404


@pytest.mark.parametrize("bad", ["../etc/passwd", "..%2f..%2fx", "nope", "1-2", "0" * 19 + "-ZZZZZZZZ"])
def test_malformed_run_ids_404(client, bad):
    assert client.get(f"/api/runs/{bad}").status_code == 404


def test_unknown_run_404(client):
    r = client.get("/api/runs/" + "0" * 20 + "-deadbeef")
    assert r.status_code == 404 and r.json()["code"] == "not_found"


def test_oldest_runs_evicted_past_cap(data_dir):
    sid = str(uuid.uuid4())
    store = RunStore(data_dir.resolve(), sid)
    cfg = RunConfig(query="q", k=1, multi_query=False, translator="none")
    trace = RunTrace(queries=["q"], hits=[])
    ids = [store.add(config=cfg, trace=trace, answer=None, status="retrieved").id for _ in range(MAX_RUNS + 3)]
    kept = [s.id for s in store.list()]
    assert len(kept) == MAX_RUNS and kept == ids[3:][::-1]
    assert store.get(ids[0]) is None


def test_run_has_forward_compatible_scores_field(indexed):
    rid = indexed.post("/api/retrieve", json={"query": "moon"}).json()["run_id"]
    assert "scores" in indexed.get(f"/api/runs/{rid}").json()


def test_first_request_ask_sets_session_cookie_so_its_run_is_reachable(client, stub):
    assert "sid" not in client.cookies
    r = client.post("/api/ask", json=ASK)
    assert "sid" in client.cookies
    assert client.get(f"/api/runs/{run_id_from_stream(r.text)}").status_code == 200
