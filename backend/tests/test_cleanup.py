import asyncio
import os
import time
import uuid

from app.chunking import RecursiveCharacterSplitter
from app.cleanup import MARKER, TRASH_PREFIX, SweepResult, sweep, sweep_forever, touch_session
from app.index import SessionIndex, get_store
from app.main import app

DAY = 24 * 3600


class Bag:
    name = "bag"

    def embed(self, texts):
        return [[float(len(t)), 1.0, 0.5] for t in texts]


def make_session(root, *, idle: float, now: float, index: bool = True) -> str:
    """A session with an uploaded file, a run, a marker `idle` seconds old, and a Chroma collection."""
    sid = str(uuid.uuid4())
    d = root / "sessions" / sid
    (d / "files").mkdir(parents=True)
    (d / "files" / "f.txt").write_text("hello world")
    (d / "runs").mkdir()
    (d / "runs" / "r.json").write_text("{}")
    touch_session(root, sid, now=now - idle)
    if index:
        SessionIndex(get_store(root), sid).rebuild([("f", "f.txt", "hello world")], RecursiveCharacterSplitter(50, 0), Bag())
    return sid


def collections(root) -> set[str]:
    return {c.name for c in get_store(root).client.list_collections()}


def test_expired_session_is_collected_files_and_vectors(data_dir):
    now = time.time()
    sid = make_session(data_dir, idle=DAY + 60, now=now)
    name = SessionIndex(get_store(data_dir), sid).collection_name
    assert name in collections(data_dir)
    res = sweep(data_dir, DAY, now=now)
    assert res.sessions == [sid]
    assert not (data_dir / "sessions" / sid).exists()
    assert name not in collections(data_dir)


def test_live_session_and_other_sessions_are_untouched(data_dir):
    now = time.time()
    dead = make_session(data_dir, idle=DAY + 60, now=now)
    live = make_session(data_dir, idle=60, now=now)
    live_name = SessionIndex(get_store(data_dir), live).collection_name
    sweep(data_dir, DAY, now=now)
    assert not (data_dir / "sessions" / dead).exists()
    assert (data_dir / "sessions" / live / "files" / "f.txt").read_text() == "hello world"
    assert (data_dir / "sessions" / live / "runs" / "r.json").exists()
    assert live_name in collections(data_dir)
    assert SessionIndex(get_store(data_dir), live).count() == 1


def test_sweep_is_idempotent(data_dir):
    now = time.time()
    make_session(data_dir, idle=DAY + 1, now=now)
    live = make_session(data_dir, idle=1, now=now)
    first = sweep(data_dir, DAY, now=now)
    second = sweep(data_dir, DAY, now=now)
    assert len(first.sessions) == 1 and second == SweepResult()
    assert (data_dir / "sessions" / live).exists()


def test_sweep_with_no_data_is_a_noop(data_dir):
    assert sweep(data_dir, DAY) == SweepResult()


def test_orphan_collection_without_session_dir_is_removed(data_dir):
    now = time.time()
    live = make_session(data_dir, idle=1, now=now)
    ghost = make_session(data_dir, idle=1, now=now)
    ghost_name = SessionIndex(get_store(data_dir), ghost).collection_name
    import shutil

    shutil.rmtree(data_dir / "sessions" / ghost)  # e.g. a crash between steps
    res = sweep(data_dir, DAY, now=now)
    assert res.orphan_collections == [ghost_name]
    assert SessionIndex(get_store(data_dir), live).count() == 1


def test_session_without_marker_falls_back_to_file_mtimes(data_dir):
    now = time.time()
    sid = make_session(data_dir, idle=1, now=now, index=False)
    (data_dir / "sessions" / sid / MARKER).unlink()
    old = now - DAY - 100
    for p in [data_dir / "sessions" / sid, *(data_dir / "sessions" / sid).rglob("*")]:
        os.utime(p, (old, old))
    assert sweep(data_dir, DAY, now=now).sessions == [sid]
    fresh = make_session(data_dir, idle=1, now=now, index=False)
    (data_dir / "sessions" / fresh / MARKER).unlink()
    assert sweep(data_dir, DAY, now=now).sessions == []  # recent files keep it alive


def test_stray_entries_are_ignored_and_crashed_trash_is_purged(data_dir):
    now = time.time()
    (data_dir / "sessions").mkdir(parents=True)
    (data_dir / "sessions" / "not-a-uuid").mkdir()
    (data_dir / "sessions" / "stray.txt").write_text("x")
    trash = data_dir / "sessions" / f"{TRASH_PREFIX}abc"
    trash.mkdir()
    sweep(data_dir, 0, now=now + 10 * DAY)
    assert (data_dir / "sessions" / "not-a-uuid").exists() and (data_dir / "sessions" / "stray.txt").exists()
    assert not trash.exists()


def test_touch_is_throttled_and_never_raises(data_dir):
    sid = str(uuid.uuid4())
    touch_session(data_dir, sid, now=1000.0)
    marker = data_dir / "sessions" / sid / MARKER
    assert marker.stat().st_mtime == 1000.0
    touch_session(data_dir, sid, now=1010.0)  # within the throttle window
    assert marker.stat().st_mtime == 1000.0
    touch_session(data_dir, sid, now=1100.0)
    assert marker.stat().st_mtime == 1100.0
    touch_session(data_dir, "not-a-uuid")  # swallowed


def test_requests_keep_a_session_alive_and_refresh_the_cookie(client, data_dir, monkeypatch):
    monkeypatch.setenv("SESSION_TTL_HOURS", "2")
    r = client.get("/api/files")
    assert "max-age=7200" in r.headers["set-cookie"].lower()
    sid = client.cookies["sid"]
    marker = data_dir / "sessions" / sid / MARKER
    old = time.time() - 3600
    os.utime(marker, (old, old))
    client.get("/api/files")  # activity slides the window
    assert time.time() - marker.stat().st_mtime < 60
    assert "max-age=7200" in client.get("/api/files").headers["set-cookie"].lower()


async def test_background_loop_collects_and_survives_failures(data_dir, monkeypatch):
    now = time.time()
    sid = make_session(data_dir, idle=DAY + 60, now=now)
    calls = {"n": 0}
    real = sweep

    def flaky(root, ttl):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("boom")
        return real(root, ttl)

    monkeypatch.setattr("app.cleanup.sweep", flaky)
    task = asyncio.create_task(sweep_forever(data_dir, DAY, 0.01))
    for _ in range(200):
        if not (data_dir / "sessions" / sid).exists():
            break
        await asyncio.sleep(0.02)
    task.cancel()
    assert not (data_dir / "sessions" / sid).exists() and calls["n"] >= 2


def test_app_lifespan_starts_and_stops_the_sweeper(data_dir, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("SESSION_SWEEP_MINUTES", "1")
    with TestClient(app) as c:
        assert c.get("/api/health").status_code == 200
