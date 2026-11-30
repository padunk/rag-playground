import json

import pytest

from app.embeddings import get_embedder
from app.llm import LLMError
from app.main import app
from app.routes_ask import get_provider_factory
from app.runs import MAX_RUNS
from tests.test_runs import ASK, Bag, KEY

BODY = {"provider": "openai_compatible", "model": "judge", "api_key": KEY, "base_url": "https://1.1.1.1/v1"}


class Judge:
    """Answers each judge prompt by recognising which metric it is."""

    name = "judge"

    def __init__(self):
        self.calls = []
        self.claims = ["Saturn V went to the moon", "It was built in 1999"]
        self.verdicts = [True, False]
        self.relevance = None
        self.questions = ["Which rocket went to the moon?", "moon rocket?", "What is bread?"]
        self.fail = None
        self.raw = None

    async def stream(self, system, user):
        self.calls.append(user)
        if self.fail:
            raise self.fail
        if self.raw is not None:
            yield self.raw
            return
        if "factual claims" in user:
            out = self.claims
        elif "supports it" in user:
            out = self.verdicts
        elif "numbered passages" in user:
            n = user.count("\n[")
            out = self.relevance or [True] + [False] * (n - 1)
        else:
            out = self.questions
        yield "Here you go: " + json.dumps(out)  # prose around the JSON must be tolerated


@pytest.fixture
def judge():
    j = Judge()
    app.dependency_overrides[get_embedder] = lambda: Bag()
    app.dependency_overrides[get_provider_factory] = lambda: (lambda params: _Answerer(j))
    yield j
    app.dependency_overrides.pop(get_embedder, None)
    app.dependency_overrides.pop(get_provider_factory, None)


class _Answerer:
    """Used for the /api/ask that creates the run (plain answer) and for scoring (judge)."""

    name = "x"

    def __init__(self, j):
        self.j = j

    async def stream(self, system, user):
        if "evaluation judge" in system:
            async for t in self.j.stream(system, user):
                yield t
        else:
            yield "Saturn V went to the moon"


@pytest.fixture
def run_id(client, judge):
    client.post("/api/files", files={"file": ("a.txt", b"Saturn rocket to the moon.", "text/plain")})
    client.post("/api/files", files={"file": ("b.txt", b"Bread needs flour.", "text/plain")})
    client.post("/api/index", json={"chunk_size": 200, "overlap": 20})
    r = client.post("/api/ask", json=ASK)
    return client.get("/api/runs").json()[0]["id"]


def test_scores_are_computed_and_attached(client, run_id, judge):
    before = client.get(f"/api/runs/{run_id}").json()
    assert before["scores"] is None
    r = client.post(f"/api/runs/{run_id}/score", json=BODY)
    assert r.status_code == 200
    s = r.json()["scores"]
    assert s["faithfulness"] == 0.5  # 1 of 2 claims supported
    assert s["context_relevance"] == 0.5  # 1 of 2 passages relevant
    assert 0 < s["answer_relevance"] <= 1
    again = client.get(f"/api/runs/{run_id}").json()
    assert again["scores"] == s
    assert {k: v for k, v in again.items() if k not in ("scores", "judge")} == {k: v for k, v in before.items() if k not in ("scores", "judge")}
    assert client.get("/api/runs").json()[0]["scores"] == s
    assert KEY not in r.text


def test_run_file_is_untouched_by_scoring(client, run_id, judge, data_dir):
    (run_file,) = [p for p in data_dir.rglob("runs/*.json") if not p.name.endswith(".scores.json")]
    raw = run_file.read_bytes()
    client.post(f"/api/runs/{run_id}/score", json=BODY)
    assert run_file.read_bytes() == raw
    assert (run_file.parent / f"{run_id}.scores.json").exists()


def test_second_score_is_rejected_and_makes_no_judge_calls(client, run_id, judge):
    client.post(f"/api/runs/{run_id}/score", json=BODY)
    n = len(judge.calls)
    r = client.post(f"/api/runs/{run_id}/score", json=BODY)
    assert r.status_code == 409 and r.json()["code"] == "already_scored"
    assert len(judge.calls) == n


def test_judge_failure_saves_nothing_and_does_not_leak_key(client, run_id, judge):
    judge.fail = LLMError("bad_key", f"rejected {KEY}")
    r = client.post(f"/api/runs/{run_id}/score", json=BODY)
    assert r.status_code == 502 and r.json()["code"] == "bad_key" and KEY not in r.text
    assert client.get(f"/api/runs/{run_id}").json()["scores"] is None
    judge.fail = None  # retry works
    assert client.post(f"/api/runs/{run_id}/score", json=BODY).status_code == 200


def test_invalid_judge_json_is_a_clean_error(client, run_id, judge):
    judge.raw = "I refuse"
    r = client.post(f"/api/runs/{run_id}/score", json=BODY)
    assert r.status_code == 502 and r.json()["code"] == "judge_invalid"
    assert client.get(f"/api/runs/{run_id}").json()["scores"] is None


def test_wrong_shape_verdicts_are_rejected(client, run_id, judge):
    judge.verdicts = [True]  # 2 claims, 1 verdict
    assert client.post(f"/api/runs/{run_id}/score", json=BODY).json()["code"] == "judge_invalid"


def test_retrieval_only_run_is_not_scorable(client, run_id, judge):
    rid = client.post("/api/retrieve", json={"query": "moon", "k": 2, "multi_query": False}).json()["run_id"]
    r = client.post(f"/api/runs/{rid}/score", json=BODY)
    assert r.status_code == 422 and r.json()["code"] == "not_scorable"


def test_provider_must_match_the_run(client, run_id, judge):
    r = client.post(f"/api/runs/{run_id}/score", json={**BODY, "provider": "anthropic"})
    assert r.status_code == 422 and r.json()["code"] == "judge_mismatch"


def test_unknown_run_404_and_no_judge_calls(client, judge):
    r = client.post("/api/runs/00000000000000000000-deadbeef/score", json=BODY)
    assert r.status_code == 404 and judge.calls == []


def test_scoring_is_opt_in(client, run_id, judge):
    assert judge.calls == []  # asking never triggers the judge


def test_eviction_removes_sidecar(client, run_id, judge, data_dir):
    client.post(f"/api/runs/{run_id}/score", json=BODY)
    for _ in range(MAX_RUNS):
        client.post("/api/retrieve", json={"query": "moon", "k": 1, "multi_query": False})
    assert not list(data_dir.rglob(f"{run_id}.scores.json"))


def test_judge_is_recorded_and_may_differ_from_the_answering_model(client, run_id, judge):
    r = client.post(f"/api/runs/{run_id}/score", json={**BODY, "model": "stronger-judge", "base_url": "https://2.2.2.2/v1"})
    assert r.status_code == 200
    j = r.json()["judge"]
    assert j == {"provider": "openai_compatible", "model": "stronger-judge", "base_url": "https://2.2.2.2/v1"}
    assert KEY not in r.text
    assert client.get("/api/runs").json()[0]["judge"] == j
    assert client.get(f"/api/runs/{run_id}").json()["judge"] == j


def test_legacy_flat_sidecar_still_reads(client, run_id, judge, data_dir):
    (path,) = data_dir.rglob(f"{run_id}.json")
    (path.parent / f"{run_id}.scores.json").write_text('{"faithfulness": 0.9}')
    got = client.get(f"/api/runs/{run_id}").json()
    assert got["scores"] == {"faithfulness": 0.9} and got["judge"] is None
