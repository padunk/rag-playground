from fastapi.testclient import TestClient

from app.main import app


def upload(client, name, data):
    r = client.post("/api/files", files={"file": (name, data, "text/plain")})
    assert r.status_code == 201
    return r.json()["id"]


def preview(client, file_id, **body):
    return client.post(f"/api/files/{file_id}/chunks/preview", json=body)


def test_preview_returns_boundaries_and_stats(client):
    text = "para one is here.\n\npara two is here.\n\npara three."
    fid = upload(client, "a.txt", text.encode())
    r = preview(client, fid, chunk_size=20, overlap=0)
    assert r.status_code == 200
    body = r.json()
    assert body["text"] == text
    assert body["chunk_count"] == len(body["chunks"]) == 3
    for c in body["chunks"]:
        assert c["size"] == c["end"] - c["start"] <= 20
    assert body["max_size"] == max(c["size"] for c in body["chunks"])
    assert body["min_size"] == min(c["size"] for c in body["chunks"])


def test_defaults_apply(client):
    fid = upload(client, "a.txt", b"short doc")
    r = preview(client, fid)
    assert r.status_code == 200
    assert r.json()["chunk_count"] == 1


def test_preview_does_not_persist(client, data_dir):
    fid = upload(client, "a.txt", b"x" * 50)
    before = sorted(p.name for p in data_dir.rglob("*"))
    preview(client, fid, chunk_size=10, overlap=2)
    assert sorted(p.name for p in data_dir.rglob("*")) == before


def test_unknown_file_is_404(client):
    r = preview(client, "deadbeef", chunk_size=10, overlap=0)
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"


def test_other_session_cannot_preview_file(data_dir):
    a, b = TestClient(app), TestClient(app)
    fid = upload(a, "secret.txt", b"secret")
    assert preview(b, fid).status_code == 404


def test_invalid_knobs_are_422(client):
    fid = upload(client, "a.txt", b"hello")
    assert preview(client, fid, chunk_size=10, overlap=10).status_code == 422
    assert preview(client, fid, chunk_size=0).status_code == 422
    assert preview(client, fid, splitter="semantic").status_code == 422
    assert preview(client, fid, separators=["x" * 100]).status_code == 422


def test_path_traversal_id_is_404(client):
    upload(client, "a.txt", b"hello")
    r = client.post("/api/files/..%2f..%2fmanifest/chunks/preview", json={})
    assert r.status_code in (404, 422)
