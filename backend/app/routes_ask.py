import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing
from dataclasses import asdict
import logging
from typing import Literal

from fastapi import APIRouter, Depends, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, SecretStr, model_validator

from app.embeddings import Embedder, get_embedder
from app.errors import UploadError
from app.index import SessionIndex
from app.llm import (
    OPENAI_DEFAULT_BASE,
    SYSTEM_PROMPT,
    AnthropicProvider,
    LLMError,
    LLMProvider,
    OpenAICompatProvider,
    allow_private_hosts,
    build_context_prompt,
    redact,
    validate_base_url,
)
from app.retrieval import retrieve
from app.routes_files import RetrieveParams, index_for, runs_for
from app.tracing import fail, set_attrs, start_root, tracer
from app.runs import LlmConfig, Run, RunError, RunStore, record_run

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ask", tags=["ask"])


class LlmParams(BaseModel):
    """Which BYO LLM to call, plus the key (per request, in memory only)."""

    provider: Literal["openai_compatible", "anthropic"]
    model: str = Field(min_length=1, max_length=200)
    api_key: SecretStr = Field(min_length=1, max_length=500)
    base_url: str | None = Field(None, max_length=500)

    @model_validator(mode="after")
    def _strip_model(self) -> "AskParams":
        self.model = self.model.strip()
        if not self.model:
            raise ValueError("model must not be blank")
        return self


class AskParams(RetrieveParams, LlmParams):
    pass


ProviderFactory = Callable[[LlmParams], LLMProvider]


def default_provider_factory(p: LlmParams) -> LLMProvider:
    key = p.api_key.get_secret_value()
    if p.provider == "anthropic":
        return AnthropicProvider(api_key=key, model=p.model)
    base = validate_base_url(p.base_url or OPENAI_DEFAULT_BASE, allow_private=allow_private_hosts())
    return OpenAICompatProvider(base_url=base, api_key=key, model=p.model)


def get_provider_factory() -> ProviderFactory:
    """Dependency so tests can substitute a stubbed completion."""
    return default_provider_factory


def _sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n"


@router.post("")
async def ask(
    params: AskParams,
    response: Response,
    idx: SessionIndex = Depends(index_for),
    embedder: Embedder = Depends(get_embedder),
    factory: ProviderFactory = Depends(get_provider_factory),
    runs: RunStore = Depends(runs_for),
) -> StreamingResponse:
    secret = params.api_key.get_secret_value()
    try:
        provider = await run_in_threadpool(factory, params)  # validates base URL before anything streams
    except LLMError as e:
        raise UploadError(422, e.code, e.message) from None

    llm_cfg = LlmConfig(
        provider=params.provider,
        model=params.model,
        base_url=params.base_url if params.provider == "openai_compatible" else None,
    )

    async def events() -> AsyncIterator[str]:
        root, root_ctx = start_root(
            "rag.query",
            **{
                "openinference.span.kind": "CHAIN",
                "rag.k": params.k,
                "rag.multi_query": params.multi_query,
                "input.value": params.query,
            },
        )
        try:
            # aclosing: on client disconnect, close the inner generator now so its spans end before the root.
            async with aclosing(_events(root, root_ctx)) as inner:
                async for chunk in inner:
                    yield chunk
        finally:
            root.end()

    async def _events(root, root_ctx) -> AsyncIterator[str]:
        # Phase 1: retrieval trace.
        try:
            trace = await run_in_threadpool(
                retrieve, idx, embedder, params.query, k=params.k, multi_query=params.multi_query, parent=root_ctx
            )
        except Exception:
            fail(root, "retrieval_failed")
            yield _sse("error", {"code": "retrieval_failed", "message": "Retrieval failed unexpectedly."})
            return

        answer: list[str] = []
        error: RunError | None = None
        gen = None
        saved: list[Run] = []  # filled from the worker thread, so a cancelled await can't hide a finished save

        def save(**kw) -> Run:
            run = record_run(
                runs, trace, query=params.query, k=params.k, multi_query=params.multi_query, llm=llm_cfg, **kw
            )
            saved.append(run)
            return run

        try:
            yield _sse("trace", {**asdict(trace), "hits": [asdict(h) for h in trace.hits]})
            if not trace.hits:
                error = RunError(
                    code="no_context",
                    message="Nothing was retrieved, so there is nothing to answer from. Index some documents first.",
                )
                yield _sse("error", error.model_dump())
            else:
                # Phase 2: generation.
                gen = tracer().start_span(
                    "generation",
                    context=root_ctx,
                    attributes={
                        "openinference.span.kind": "LLM",
                        "llm.provider": params.provider,
                        "llm.model_name": params.model,
                    },
                )
                try:
                    t0 = time.perf_counter()
                    first = True
                    # aclosing: on client disconnect, release the provider's HTTP stream now instead of at GC.
                    async with aclosing(
                        provider.stream(SYSTEM_PROMPT, build_context_prompt(params.query, trace.hits))
                    ) as stream:
                        async for text in stream:
                            if first:
                                first = False
                                set_attrs(gen, **{"rag.first_token_ms": round((time.perf_counter() - t0) * 1000, 2)})
                            answer.append(text)
                            yield _sse("token", {"text": text})
                    set_attrs(gen, **{"rag.answer_chars": sum(map(len, answer))})
                    yield _sse("done", {})
                except LLMError as e:
                    error = RunError(code=e.code, message=redact(e.message, secret))
                    fail(gen, e.code)  # code only: never record exception text (may carry request details)
                    yield _sse("error", error.model_dump())
                except (asyncio.CancelledError, GeneratorExit):
                    fail(gen, "client_disconnected")
                    raise
                except Exception:
                    # Deliberately generic: unexpected exception text could carry request details.
                    error = RunError(code="internal", message="Generation failed unexpectedly.")
                    fail(gen, "internal")
                    yield _sse("error", error.model_dump())
                finally:
                    gen.end()  # also runs if the client disconnects mid-stream

            if error:
                fail(root, error.code)

            # Freeze the run (never includes the key: LlmConfig has no key field).
            try:
                run = await run_in_threadpool(
                    save,
                    answer="".join(answer) if answer else None,
                    status="failed" if error else "answered",
                    error=error,
                )
                yield _sse("run", {"run_id": run.id})
            except Exception:
                # A bookkeeping failure must not turn a finished answer into an error, but it must be visible.
                logger.exception("Failed to record run")
        except (asyncio.CancelledError, GeneratorExit):
            # The client went away mid-answer. Keep what was produced as a failed run so it still shows up
            # in history and traces. Synchronous on purpose: awaiting inside a cancelled task would be cancelled too.
            fail(root, "client_disconnected")
            set_attrs(root, **{"rag.cancelled": True})
            if not saved:
                try:
                    save(
                        answer="".join(answer) if answer else None,
                        status="failed",
                        # Keep a real failure (LLM error, no_context) that was already decided before the disconnect.
                        error=error
                        or RunError(
                            code="client_disconnected", message="The client disconnected before the answer finished."
                        ),
                    )
                except Exception:
                    logger.exception("Failed to record run after client disconnect")
            raise

    streaming = StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
    # Returning our own Response drops cookies set on the injected one (a brand-new session's sid).
    for cookie in response.headers.getlist("set-cookie"):
        streaming.headers.append("set-cookie", cookie)
    return streaming
