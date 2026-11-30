"""POST /api/runs/{id}/score: explicit, on-demand LLM-as-judge scoring (D15). Default off, costs the user's key."""

import threading

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool

from app.embeddings import Embedder, get_embedder
from app.errors import UploadError
from app.llm import LLMError, redact
from app.routes_ask import LlmParams, ProviderFactory, get_provider_factory
from app.routes_files import runs_for
from app.runs import JudgeConfig, Run, RunStore
from app.scoring import score_run

router = APIRouter(prefix="/api/runs", tags=["runs"])

_inflight: set[tuple[str, str]] = set()  # (session dir, run id): one scoring at a time per run
_inflight_lock = threading.Lock()


@router.post("/{run_id}/score", response_model=Run)
async def score(
    run_id: str,
    params: LlmParams,
    runs: RunStore = Depends(runs_for),
    embedder: Embedder = Depends(get_embedder),
    factory: ProviderFactory = Depends(get_provider_factory),
) -> Run:
    run = await run_in_threadpool(runs.get, run_id)
    if run is None:
        raise UploadError(404, "not_found", "That run is not in this session.")
    if run.scores:
        raise UploadError(409, "already_scored", "This run has already been scored.")
    if run.status != "answered" or not run.answer or not run.trace.hits:
        raise UploadError(422, "not_scorable", "Only runs with a completed answer can be scored.")
    if run.config.llm is None or params.provider != run.config.llm.provider:
        raise UploadError(422, "judge_mismatch", "Score with the same provider the run used.")

    secret = params.api_key.get_secret_value()
    try:
        provider = await run_in_threadpool(factory, params)
    except LLMError as e:
        raise UploadError(422, e.code, e.message) from None

    # The judge may be a different model than the one that answered (e.g. a stronger one); record who it was.
    judge = JudgeConfig(
        provider=params.provider,
        model=params.model,
        base_url=params.base_url.strip().rstrip("/") if params.provider == "openai_compatible" and params.base_url else None,
    )
    token = (str(runs.dir), run_id)
    with _inflight_lock:
        if token in _inflight:
            raise UploadError(409, "scoring_in_progress", "This run is already being scored.")
        _inflight.add(token)
    try:
        try:
            scores = await score_run(provider, embedder, run)
        except LLMError as e:
            raise UploadError(502, e.code, redact(e.message, secret)) from None
        except Exception:
            raise UploadError(502, "internal", "Scoring failed unexpectedly.") from None
        try:
            scored = await run_in_threadpool(runs.add_scores, run_id, scores, judge)
        except FileExistsError:
            raise UploadError(409, "already_scored", "This run has already been scored.") from None
        if scored is None:
            raise UploadError(404, "not_found", "That run is not in this session.")
        return scored
    finally:
        with _inflight_lock:
            _inflight.discard(token)

