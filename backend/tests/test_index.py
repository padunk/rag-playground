import hashlib
from pathlib import Path

import chromadb
import pytest

from app.embeddings import FastEmbedEmbedder, get_embedder
from app.main import app


class FakeEmbedder:
    name = "fake-hash"

    def embed(self, texts):
        out = []
        for t in texts:
            h = hashlib.sha256(t.encode()).digest()
            out.append([b / 255 for b in h[:8]])
        return out


@pytest.fixture(autouse=True)
def fake_embedder():
    app.dependency_overrides[get_embedder] = lambda: FakeEmbedder()
    yield
    app.dependency_overrides.pop(get_embedder, None)


def upload(client, name, text):
    r = client.post("/api/files", files={"file": (name, text.encode(), "text/plain")})
    assert r.status_code == 201
    return r.json()["id"]


def collection(data_dir: Path, sid: str):
    import uuid

    c = chromadb.PersistentClient(path=str(data_dir / "chroma"))
    return c.get_collection(f"s_{uuid.UUID(sid).hex}")


def test_index_stores_chunks_in_session_collection(client, data_dir):
    upload(client, "a.txt", "alpha para.\n\nbeta para.\n\ngamma para.")
    r = client.post("/api/index", json={"chunk_size": 14, "overlap": 0})
    assert r.status_code == 200
    body = r.json()
    assert body == {"vector_count": 3, "file_count": 1, "model": "fake-hash"}
    col = collection(data_dir, client.cookies["sid"])
    got = col.get(include=["documents", "metadatas"])
    assert sorted(got["documents"]) == ["alpha para.\n\n", "beta para.\n\n", "gamma para."]
    assert all(m["file_name"] == "a.txt" for m in got["metadatas"])
    assert client.get("/api/index").json()["vector_count"] == 3


def test_reindex_replaces_not_duplicates(client, data_dir):
    upload(client, "a.txt", "one.\n\ntwo.\n\nthree.\n\nfour.")
    assert client.post("/api/index", json={"chunk_size": 6, "overlap": 0}).json()["vector_count"] == 4
    assert client.post("/api/index", json={"chunk_size": 6, "overlap": 0}).json()["vector_count"] == 4
    r = client.post("/api/index", json={"chunk_size": 1000, "overlap": 0})
    assert r.json()["vector_count"] == 1
    assert collection(data_dir, client.cookies["sid"]).count() == 1


def test_indexes_all_files(client):
    upload(client, "a.txt", "aaa")
    upload(client, "b.txt", "bbb")
    body = client.post("/api/index", json={}).json()
    assert body["vector_count"] == 2 and body["file_count"] == 2


def test_sessions_are_isolated(client, data_dir):
    from fastapi.testclient import TestClient

    upload(client, "a.txt", "mine")
    other = TestClient(app)
    upload(other, "b.txt", "theirs one.\n\ntheirs two.")
    client.post("/api/index", json={"chunk_size": 12, "overlap": 0})
    other.post("/api/index", json={"chunk_size": 12, "overlap": 0})
    assert collection(data_dir, client.cookies["sid"]).count() == 1
    assert collection(data_dir, other.cookies["sid"]).count() == 2
    assert client.get("/api/index").json()["vector_count"] == 1


def test_status_before_indexing_is_zero(client):
    assert client.get("/api/index").json()["vector_count"] == 0


def test_empty_session_indexes_zero(client):
    assert client.post("/api/index", json={}).json()["vector_count"] == 0


def test_invalid_knobs_422(client):
    assert client.post("/api/index", json={"chunk_size": 10, "overlap": 10}).status_code == 422


def test_real_fastembed_local_model(tmp_path):
    emb = FastEmbedEmbedder(cache_dir=tmp_path / "models")
    vecs = emb.embed(["hello world", "goodbye"])
    assert len(vecs) == 2 and len(vecs[0]) == 384


def test_too_many_chunks_across_files_422(client):
    upload(client, "a.txt", "x" * 15_000)
    upload(client, "b.txt", "y" * 15_000)
    r = client.post("/api/index", json={"chunk_size": 1, "overlap": 0})
    assert r.status_code == 422 and r.json()["code"] == "too_many_chunks"
