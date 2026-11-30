import hashlib
import os
import uuid
from pathlib import Path

import chromadb
import pytest
from fastapi.testclient import TestClient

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


@pytest.mark.skipif(
    not os.environ.get("RUN_MODEL_TESTS"),
    reason="downloads the embedding model; set RUN_MODEL_TESTS=1 to run",
)
def test_real_fastembed_local_model(tmp_path):
    emb = FastEmbedEmbedder(cache_dir=tmp_path / "models")
    vecs = emb.embed(["hello world", "goodbye"])
    assert len(vecs) == 2 and len(vecs[0]) == 384


def test_too_many_chunks_across_files_422(client):
    upload(client, "a.txt", "x" * 15_000)
    upload(client, "b.txt", "y" * 15_000)
    r = client.post("/api/index", json={"chunk_size": 1, "overlap": 0})
    assert r.status_code == 422 and r.json()["code"] == "too_many_chunks"


def test_failed_embed_keeps_old_index(client, data_dir):
    upload(client, "a.txt", "keep one.\n\nkeep two.")
    client.post("/api/index", json={"chunk_size": 10, "overlap": 0})
    sid = client.cookies["sid"]
    before = collection(data_dir, sid).count()

    class Boom(FakeEmbedder):
        def embed(self, texts):
            raise RuntimeError("model download failed")

    app.dependency_overrides[get_embedder] = lambda: Boom()
    r = TestClient(app, raise_server_exceptions=False, cookies=client.cookies).post(
        "/api/index", json={"chunk_size": 10, "overlap": 0}
    )
    assert r.status_code == 500
    assert collection(data_dir, sid).count() == before


def test_failed_write_cleans_temp_and_keeps_old(client, data_dir, monkeypatch):
    from chromadb.api.models.Collection import Collection

    upload(client, "a.txt", "keep one.\n\nkeep two.")
    client.post("/api/index", json={"chunk_size": 10, "overlap": 0})
    sid = client.cookies["sid"]
    before = collection(data_dir, sid).count()

    def boom(self, *a, **k):
        raise RuntimeError("disk full")

    with monkeypatch.context() as m:
        m.setattr(Collection, "add", boom)
        r = TestClient(app, raise_server_exceptions=False, cookies=client.cookies).post(
            "/api/index", json={"chunk_size": 1000, "overlap": 0}
        )
    assert r.status_code == 500
    assert _collection_names(data_dir) == [f"s_{uuid.UUID(sid).hex}"]
    assert collection(data_dir, sid).count() == before


def _collection_names(data_dir):
    return [c.name for c in chromadb.PersistentClient(path=str(data_dir / "chroma")).list_collections()]


def test_failed_rename_restores_old_index(client, data_dir, monkeypatch):
    from chromadb.api.models.Collection import Collection

    upload(client, "a.txt", "keep one.\n\nkeep two.")
    client.post("/api/index", json={"chunk_size": 10, "overlap": 0})
    sid = client.cookies["sid"]
    live = f"s_{uuid.UUID(sid).hex}"
    before = collection(data_dir, sid).count()
    real_modify = Collection.modify

    def flaky_modify(self, *a, **k):
        # Fail only the final rename of the new temp collection into the live name.
        if k.get("name") == live and self.name.startswith("tmp_") and not self.name.startswith("tmp_old_"):
            raise RuntimeError("sqlite error")
        return real_modify(self, *a, **k)

    with monkeypatch.context() as m:
        m.setattr(Collection, "modify", flaky_modify)
        r = TestClient(app, raise_server_exceptions=False, cookies=client.cookies).post(
            "/api/index", json={"chunk_size": 1000, "overlap": 0}
        )
    assert r.status_code == 500
    assert _collection_names(data_dir) == [live]
    assert collection(data_dir, sid).count() == before


def test_stale_temp_collections_purged_on_open(data_dir):
    from app.index import get_store, reset_stores

    chromadb.PersistentClient(path=str(data_dir / "chroma")).create_collection("tmp_orphan")
    reset_stores()
    get_store(data_dir.resolve())
    assert _collection_names(data_dir) == []


def test_store_rebuilt_if_data_dir_wiped(data_dir):
    import shutil

    from app.index import get_store

    root = data_dir.resolve()
    first = get_store(root)
    shutil.rmtree(root)
    second = get_store(root)
    assert second is not first
    second.client.create_collection("still_works")  # a reused stale Chroma system would be read-only
    assert [c.name for c in second.client.list_collections()] == ["still_works"]


def _bag3():
    class Bag3:
        name = "bag3"

        def embed(self, texts):
            return [[float(len(t)), 1.0, 0.5] for t in texts]

    return Bag3()


def test_commit_runs_under_the_store_lock_and_a_failing_commit_keeps_the_old_index(tmp_path):
    from app.chunking import RecursiveCharacterSplitter
    from app.index import SessionIndex, get_store

    store = get_store(tmp_path)
    idx = SessionIndex(store, "11111111-1111-1111-1111-111111111111")
    sp = RecursiveCharacterSplitter(50, 0)
    seen = {}

    idx.rebuild([("f", "f.txt", "hello world")], sp, _bag3(), commit=lambda: seen.update(locked=store.lock.locked()))
    assert seen == {"locked": True} and idx.count() == 1

    def boom():
        raise OSError("disk full")

    import pytest

    with pytest.raises(OSError):
        idx.rebuild([("f", "f.txt", "a much longer text " * 20)], sp, _bag3(), commit=boom)
    assert idx.count() == 1  # old index still live


def test_rollback_runs_when_the_swap_fails(tmp_path, monkeypatch):
    import pytest

    from app.chunking import RecursiveCharacterSplitter
    from app.index import SessionIndex, get_store

    idx = SessionIndex(get_store(tmp_path), "22222222-2222-2222-2222-222222222222")
    log = []
    monkeypatch.setattr(SessionIndex, "_swap_in", lambda self, temp: (_ for _ in ()).throw(RuntimeError("swap")))
    with pytest.raises(RuntimeError):
        idx.rebuild([("f", "f.txt", "x y z")], RecursiveCharacterSplitter(50, 0), _bag3(), commit=lambda: log.append("c"), rollback=lambda: log.append("r"))
    assert log == ["c", "r"]
