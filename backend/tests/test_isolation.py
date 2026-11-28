import uuid

from fastapi.testclient import TestClient

from app.main import app
from app.storage import SessionStore


def test_session_cookie_is_issued_on_first_visit(data_dir):
    client = TestClient(app)
    r = client.get("/api/files")
    assert r.status_code == 200
    sid = r.cookies.get("sid") or client.cookies.get("sid")
    assert uuid.UUID(sid)  # canonical UUID


def test_cookie_is_httponly_and_lax(data_dir):
    r = TestClient(app).get("/api/files")
    header = r.headers["set-cookie"].lower()
    assert "httponly" in header
    assert "samesite=lax" in header


def test_sessions_cannot_see_each_others_files(data_dir):
    a, b = TestClient(app), TestClient(app)
    a.post("/api/files", files={"file": ("secret-a.txt", b"A only", "text/plain")})
    assert [f["name"] for f in a.get("/api/files").json()] == ["secret-a.txt"]
    assert b.get("/api/files").json() == []


def test_sessions_get_separate_directories(data_dir):
    a, b = TestClient(app), TestClient(app)
    a.post("/api/files", files={"file": ("a.txt", b"A", "text/plain")})
    b.post("/api/files", files={"file": ("b.txt", b"B", "text/plain")})
    sid_a = a.cookies.get("sid")
    sid_b = b.cookies.get("sid")
    assert sid_a != sid_b
    assert SessionStore(data_dir, sid_a).dir != SessionStore(data_dir, sid_b).dir
    assert [f["name"] for f in b.get("/api/files").json()] == ["b.txt"]


def test_forged_or_malformed_cookie_gets_a_fresh_session(data_dir):
    client = TestClient(app)
    r = client.get("/api/files", headers={"Cookie": "sid=../../../../etc"})
    assert r.status_code == 200
    issued = r.cookies.get("sid")
    assert issued is not None and issued != "../../../../etc"
    assert uuid.UUID(issued)
    assert not (data_dir.parent / "etc").exists()


def test_valid_cookie_is_reused(data_dir):
    client = TestClient(app)
    client.post("/api/files", files={"file": ("keep.txt", b"k", "text/plain")})
    sid = client.cookies.get("sid")
    client.get("/api/files")
    assert client.cookies.get("sid") == sid
    assert [f["name"] for f in client.get("/api/files").json()] == ["keep.txt"]
