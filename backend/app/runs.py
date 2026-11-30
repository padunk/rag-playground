"""Runs (D12): immutable, comparable records of one query. Stored per session as one JSON file each.

A Run is created once and never modified: files are opened with exclusive-create and there is no
update or delete path. Eval scores (ticket 09) live in a sidecar `<id>.scores.json`, also exclusive-create, merged into `Run.scores`
on read, so the Run file itself stays byte-identical.
"""

import json
import os
import re
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.retrieval import Trace

MAX_RUNS = 100  # per session; oldest evicted (ticket 10 adds TTL cleanup on top)
_ID_RE = re.compile(r"^\d{19,20}-[0-9a-f]{8}$")
_lock = threading.Lock()


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class ChunkingConfig(Frozen):
    splitter: str
    chunk_size: int
    overlap: int
    separators: list[str]


class IndexConfig(Frozen):
    chunking: ChunkingConfig
    embedder: str


class LlmConfig(Frozen):
    """Never includes the API key."""

    provider: str
    model: str
    base_url: str | None = None


class JudgeConfig(Frozen):
    """Which LLM produced a run's scores. Never includes the API key."""

    provider: str
    model: str
    base_url: str | None = None


class RunConfig(Frozen):
    query: str
    k: int
    multi_query: bool
    translator: str
    index: IndexConfig | None = None  # None if the index predates config tracking
    llm: LlmConfig | None = None  # None for retrieval-only runs


class RunHit(Frozen):
    chunk_id: str
    file_id: str
    file_name: str
    chunk_index: int
    start: int
    end: int
    text: str
    score: float
    matched_queries: list[int]


class RunTrace(Frozen):
    queries: list[str]
    hits: list[RunHit]


class RunError(Frozen):
    code: str
    message: str


class Run(Frozen):
    id: str
    created_at: str
    config: RunConfig
    trace: RunTrace
    answer: str | None = None
    status: Literal["retrieved", "answered", "failed"]
    error: RunError | None = None
    scores: dict[str, float] | None = None  # merged from the sidecar on read
    judge: JudgeConfig | None = None  # who scored it (may differ from the run's own model)


class RunSummary(Frozen):
    id: str
    created_at: str
    query: str
    status: Literal["retrieved", "answered", "failed"]
    answer_preview: str | None = None
    hit_count: int
    model: str | None = None
    scores: dict[str, float] | None = None
    judge: JudgeConfig | None = None


def summarize(run: Run) -> RunSummary:
    preview = run.answer[:140] if run.answer else None
    return RunSummary(
        id=run.id,
        created_at=run.created_at,
        query=run.config.query,
        status=run.status,
        answer_preview=preview,
        hit_count=len(run.trace.hits),
        model=run.config.llm.model if run.config.llm else None,
        scores=run.scores,
        judge=run.judge,
    )


def new_run_id() -> str:
    # Time-ordered so lexical sort == chronological; suffix avoids same-nanosecond collisions.
    return f"{time.time_ns():020d}-{uuid.uuid4().hex[:8]}"


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class RunStore:
    def __init__(self, root: Path, sid: str) -> None:
        self.dir = root / "sessions" / str(uuid.UUID(sid))
        self.runs_dir = self.dir / "runs"
        self.index_config_path = self.dir / "index_config.json"

    # --- index config (what the current index was built with) ---
    def save_index_config(self, cfg: IndexConfig) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.index_config_path.with_suffix(".json.tmp")
        tmp.write_text(cfg.model_dump_json(), encoding="utf-8")
        tmp.replace(self.index_config_path)

    def load_index_config(self) -> IndexConfig | None:
        try:
            return IndexConfig.model_validate_json(self.index_config_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None

    # --- runs ---
    def add(self, *, config: RunConfig, trace: RunTrace, answer: str | None, status: str, error: RunError | None = None) -> Run:
        run = Run(
            id=new_run_id(),
            created_at=now_iso(),
            config=config,
            trace=trace,
            answer=answer,
            status=status,  # type: ignore[arg-type]
            error=error,
        )
        with _lock:
            self.runs_dir.mkdir(parents=True, exist_ok=True)
            # "x" = exclusive create: a Run file can never be overwritten.
            with open(self.runs_dir / f"{run.id}.json", "x", encoding="utf-8") as f:
                f.write(run.model_dump_json())
            self._evict()
        return run

    def _ids(self) -> list[str]:
        if not self.runs_dir.exists():
            return []
        return sorted(p.stem for p in self.runs_dir.glob("*.json") if _ID_RE.match(p.stem))

    def _evict(self) -> None:
        ids = self._ids()
        for old in ids[: max(0, len(ids) - MAX_RUNS)]:
            (self.runs_dir / f"{old}.json").unlink(missing_ok=True)
            (self.runs_dir / f"{old}.scores.json").unlink(missing_ok=True)

    def get(self, run_id: str) -> Run | None:
        if not _ID_RE.match(run_id):
            return None
        try:
            run = Run.model_validate_json((self.runs_dir / f"{run_id}.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None
        scores, judge = self._read_scores(run_id)
        return run.model_copy(update={"scores": scores, "judge": judge}) if scores else run

    def _read_scores(self, run_id: str) -> tuple[dict[str, float] | None, JudgeConfig | None]:
        try:
            raw = json.loads((self.runs_dir / f"{run_id}.scores.json").read_text(encoding="utf-8"))
            # Sidecars written before the judge was recorded were a flat {metric: value} object.
            flat = raw.get("scores") if isinstance(raw.get("scores"), dict) else raw
            scores = {str(k): float(v) for k, v in flat.items()}
        except (FileNotFoundError, ValueError, AttributeError, TypeError):
            return None, None
        try:
            # A bad judge record must not hide valid scores.
            judge = JudgeConfig.model_validate(raw["judge"]) if isinstance(raw.get("judge"), dict) else None
        except ValueError:
            judge = None
        return scores, judge

    def add_scores(self, run_id: str, scores: dict[str, float], judge: JudgeConfig) -> Run | None:
        """Attach scores once. Returns None if the run is gone; raises FileExistsError if already scored."""
        if not _ID_RE.match(run_id):
            return None
        with _lock:
            if not (self.runs_dir / f"{run_id}.json").exists():
                return None
            # Write a temp file then hard-link it into place: link() fails with FileExistsError if the
            # sidecar exists (exclusive create), and readers never see a partial file.
            final = self.runs_dir / f"{run_id}.scores.json"
            tmp = self.runs_dir / f"{run_id}.scores.tmp"
            tmp.write_text(json.dumps({"scores": scores, "judge": judge.model_dump()}), encoding="utf-8")
            try:
                os.link(tmp, final)
            finally:
                tmp.unlink(missing_ok=True)
        return self.get(run_id)

    def list(self) -> list[RunSummary]:
        out = []
        for run_id in reversed(self._ids()):  # newest first
            run = self.get(run_id)
            if run is not None:
                out.append(summarize(run))
        return out


def record_run(
    runs: RunStore,
    trace: Trace,
    *,
    query: str,
    k: int,
    multi_query: bool,
    answer: str | None,
    status: str,
    error: RunError | None = None,
    llm: LlmConfig | None = None,
) -> Run:
    """Freeze this query's config + trace (+ answer) into an immutable Run."""
    config = RunConfig(
        query=query,
        k=k,
        multi_query=multi_query,
        translator=trace.translator,
        index=runs.load_index_config(),
        llm=llm,
    )
    run_trace = RunTrace.model_validate({"queries": trace.queries, "hits": [vars(h) for h in trace.hits]})
    return runs.add(config=config, trace=run_trace, answer=answer, status=status, error=error)
