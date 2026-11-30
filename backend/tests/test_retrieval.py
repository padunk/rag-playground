import os
from pathlib import Path

import pytest

from app.embeddings import FastEmbedEmbedder, get_embedder
from app.main import app
from app.translation import NoTranslation, RuleBasedMultiQuery

CORPUS = {
    "cats.txt": "Cats are small carnivorous mammals. They purr and groom themselves often.",
    "space.txt": "The Apollo program landed astronauts on the Moon in 1969 using Saturn V rockets.",
    "cooking.txt": "To bake sourdough bread you need flour, water, salt and an active starter.",
}


needs_model = pytest.mark.skipif(
    not os.environ.get("RUN_MODEL_TESTS"),
    reason="uses the real embedding model (downloads once); set RUN_MODEL_TESTS=1 to run",
)
MODEL_CACHE = Path(__file__).resolve().parents[1] / ".model-cache"


@pytest.fixture(scope="module")
def real_embedder():
    # Real model on a known corpus (ticket requirement), cached across runs.
    return FastEmbedEmbedder(cache_dir=MODEL_CACHE)


@pytest.fixture
def indexed(client, real_embedder):
    app.dependency_overrides[get_embedder] = lambda: real_embedder
    for name, text in CORPUS.items():
        r = client.post("/api/files", files={"file": (name, text.encode(), "text/plain")})
        assert r.status_code == 201
    r = client.post("/api/index", json={"chunk_size": 200, "overlap": 0})
    assert r.json()["vector_count"] == 3
    yield client
    app.dependency_overrides.pop(get_embedder, None)


def test_translators_are_deterministic_and_original_first():
    q = "What do astronauts use to reach the Moon?"
    out = RuleBasedMultiQuery().translate(q)
    assert out[0] == q and len(out) == len(set(out)) >= 2
    assert out == RuleBasedMultiQuery().translate(q)
    assert NoTranslation().translate(q) == [q]


@needs_model
def test_retrieves_relevant_chunk_first_with_trace_shape(indexed):
    r = indexed.post("/api/retrieve", json={"query": "Which rockets went to the Moon?", "k": 3})
    assert r.status_code == 200
    t = r.json()
    assert t["k"] == 3 and t["multi_query"] is True
    assert t["queries"][0] == "Which rockets went to the Moon?" and len(t["queries"]) > 1
    assert [h["file_name"] for h in t["hits"]][0] == "space.txt"
    scores = [h["score"] for h in t["hits"]]
    assert scores == sorted(scores, reverse=True) and all(-1 <= s <= 1 for s in scores)
    top = t["hits"][0]
    assert top["text"] == CORPUS["space.txt"][top["start"] : top["end"]]
    assert top["matched_queries"] and all(0 <= i < len(t["queries"]) for i in top["matched_queries"])


@needs_model
def test_k_limits_results(indexed):
    t = indexed.post("/api/retrieve", json={"query": "bread", "k": 1}).json()
    assert len(t["hits"]) == 1 and t["hits"][0]["file_name"] == "cooking.txt"
    assert len(indexed.post("/api/retrieve", json={"query": "bread", "k": 10}).json()["hits"]) == 3


@needs_model
def test_multi_query_off_runs_only_original(indexed):
    t = indexed.post("/api/retrieve", json={"query": "How do cats purr?", "multi_query": False}).json()
    assert t["queries"] == ["How do cats purr?"] and t["translator"] == "none"
    assert t["hits"][0]["file_name"] == "cats.txt"
    assert all(h["matched_queries"] == [0] for h in t["hits"])


@needs_model
def test_chunks_deduped_across_queries(indexed):
    t = indexed.post("/api/retrieve", json={"query": "cats purr groom", "k": 3}).json()
    ids = [h["chunk_id"] for h in t["hits"]]
    assert len(ids) == len(set(ids))


def test_empty_retrieval_when_nothing_indexed(client):
    app.dependency_overrides[get_embedder] = lambda: _Fake()
    try:
        t = client.post("/api/retrieve", json={"query": "anything"}).json()
    finally:
        app.dependency_overrides.pop(get_embedder, None)
    assert t["hits"] == [] and t["queries"]


class _Fake:
    name = "fake"

    def embed(self, texts):
        return [[1.0] + [0.0] * 7 for _ in texts]


@pytest.mark.parametrize("body", [{"query": ""}, {"query": "   "}, {"query": "x", "k": 0}, {"query": "x", "k": 51}])
def test_invalid_params_422(client, body):
    assert client.post("/api/retrieve", json=body).status_code == 422


class _BagEmbedder:
    """Deterministic bag-of-keywords vectors so ordering is predictable without the real model."""

    name = "bag"
    VOCAB = ["cat", "purr", "moon", "rocket", "bread", "flour"]

    def embed(self, texts):
        out = []
        for t in texts:
            low = t.lower()
            v = [float(low.count(w)) for w in self.VOCAB]
            out.append(v if any(v) else [0.01] * len(v))
        return out


@pytest.fixture
def bag_indexed(client):
    app.dependency_overrides[get_embedder] = lambda: _BagEmbedder()
    for name, text in CORPUS.items():
        client.post("/api/files", files={"file": (name, text.encode(), "text/plain")})
    assert client.post("/api/index", json={"chunk_size": 200, "overlap": 0}).json()["vector_count"] == 3
    yield client
    app.dependency_overrides.pop(get_embedder, None)


def test_fake_embedder_ordering_k_and_dedupe(bag_indexed):
    t = bag_indexed.post("/api/retrieve", json={"query": "moon rocket", "k": 3}).json()
    assert [h["file_name"] for h in t["hits"]][0] == "space.txt"
    ids = [h["chunk_id"] for h in t["hits"]]
    assert len(ids) == len(set(ids)) == 3
    scores = [h["score"] for h in t["hits"]]
    assert scores == sorted(scores, reverse=True)
    assert len(bag_indexed.post("/api/retrieve", json={"query": "moon", "k": 1}).json()["hits"]) == 1


def test_scores_are_cosine_similarity(bag_indexed):
    top = bag_indexed.post("/api/retrieve", json={"query": "bread flour", "k": 1, "multi_query": False}).json()["hits"][0]
    assert top["file_name"] == "cooking.txt" and 0.9 < top["score"] <= 1.0
