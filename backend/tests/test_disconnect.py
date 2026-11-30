import asyncio
import json
import uuid

from app.embeddings import get_embedder
from app.main import app
from app.routes_ask import get_provider_factory
from tests.test_ask import BODY, Bag, indexed, stub  # noqa: F401  (fixtures)
from tests.test_tracing import by_name, spans  # noqa: F401


class SlowProvider:
    name = "slow"

    async def stream(self, system, user):
        yield "partial "
        await asyncio.sleep(30)  # the client leaves while we wait here
        yield "never"


async def _ask_then_disconnect(sid: str, wait_for: str):
    """Drive the ASGI app by hand: read the stream until `wait_for` shows up, then send http.disconnect."""
    body = json.dumps(BODY).encode()
    seen = asyncio.Event()
    sent_body = False

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        await seen.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body" and wait_for.encode() in message.get("body", b""):
            seen.set()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "path": "/api/ask",
        "raw_path": b"/api/ask",
        "query_string": b"",
        "headers": [(b"content-type", b"application/json"), (b"cookie", f"sid={sid}".encode())],
        "client": ("test", 1),
        "server": ("test", 80),
        "scheme": "http",
    }
    await asyncio.wait_for(app(scope, receive, send), timeout=10)


def saved_runs(data_dir):
    return [json.loads(p.read_text()) for p in data_dir.rglob("runs/*.json") if not p.name.endswith(".scores.json")]


async def test_disconnect_mid_answer_is_saved_as_a_failed_run_with_the_partial_answer(indexed, data_dir, spans):
    sid = indexed.cookies["sid"]
    uuid.UUID(sid)
    app.dependency_overrides[get_provider_factory] = lambda: (lambda params: SlowProvider())
    app.dependency_overrides[get_embedder] = lambda: Bag()
    before = len(saved_runs(data_dir))
    await _ask_then_disconnect(sid, wait_for="partial")
    runs = saved_runs(data_dir)
    assert len(runs) == before + 1
    run = next(r for r in runs if r["error"] and r["error"]["code"] == "client_disconnected")
    assert run["status"] == "failed" and run["answer"] == "partial " and len(run["trace"]["hits"]) > 0

    s = by_name(spans)
    assert s["rag.query"].attributes["rag.cancelled"] is True
    assert s["rag.query"].status.description == "client_disconnected"
    assert s["generation"].status.description == "client_disconnected"
    assert s["generation"].end_time <= s["rag.query"].end_time  # child ends before the root
