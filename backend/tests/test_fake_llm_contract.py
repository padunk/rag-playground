"""The e2e fake LLM recognises the backend's judge prompts by wording. Fail here, not in a browser, if they drift."""

import importlib.util
import json
from pathlib import Path

import pytest

from app.runs import Run, RunConfig, RunHit, RunTrace
from app.scoring import score_run

SERVER = Path(__file__).resolve().parents[2] / "e2e" / "fake-llm" / "server.py"


@pytest.fixture(scope="module")
def fake():
    spec = importlib.util.spec_from_file_location("fake_llm_server", SERVER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Bag:
    name = "bag"

    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


async def test_every_scoring_prompt_is_recognised_by_the_fake_llm(fake):
    hit = RunHit(chunk_id="f:0", file_id="f", file_name="a.txt", chunk_index=0, start=0, end=5, text="Saturn V", score=0.9, matched_queries=[0])
    run = Run(
        id="x",
        created_at="t",
        config=RunConfig(query="q?", k=1, multi_query=False, translator="none"),
        trace=RunTrace(queries=["q?"], hits=[hit]),
        answer="Saturn V flew.",
        status="answered",
    )
    seen: list[str] = []

    class Recorder:
        name = "rec"

        async def stream(self, system, user):
            assert "evaluation judge" in system
            seen.append(user)
            yield fake.judge_reply(user)  # raises UnknownJudgePrompt if the wording drifted

    scores = await score_run(Recorder(), Bag(), run)
    assert len(seen) == 4 and set(scores) == {"faithfulness", "context_relevance", "answer_relevance"}


def test_unknown_prompt_fails_loudly(fake):
    with pytest.raises(fake.UnknownJudgePrompt):
        fake.judge_reply("something else entirely")
    assert json.loads(fake.judge_reply("Reply... different questions ..."))
