import json
from collections.abc import AsyncIterator, Callable
from dataclasses import asdict
from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import Field, SecretStr, model_validator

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
from app.routes_files import RetrieveParams, index_for

router = APIRouter(prefix="/api/ask", tags=["ask"])


class AskParams(RetrieveParams):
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


ProviderFactory = Callable[[AskParams], LLMProvider]


def default_provider_factory(p: AskParams) -> LLMProvider:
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
    idx: SessionIndex = Depends(index_for),
    embedder: Embedder = Depends(get_embedder),
    factory: ProviderFactory = Depends(get_provider_factory),
) -> StreamingResponse:
    secret = params.api_key.get_secret_value()
    try:
        provider = await run_in_threadpool(factory, params)  # validates base URL before anything streams
    except LLMError as e:
        raise UploadError(422, e.code, e.message) from None

    async def events() -> AsyncIterator[str]:
        # Phase 1: retrieval trace.
        try:
            trace = await run_in_threadpool(
                retrieve, idx, embedder, params.query, k=params.k, multi_query=params.multi_query
            )
        except Exception:
            yield _sse("error", {"code": "retrieval_failed", "message": "Retrieval failed unexpectedly."})
            return
        yield _sse("trace", {**asdict(trace), "hits": [asdict(h) for h in trace.hits]})
        if not trace.hits:
            yield _sse("error", {"code": "no_context", "message": "Nothing was retrieved, so there is nothing to answer from. Index some documents first."})
            return
        # Phase 2: generation.
        try:
            async for text in provider.stream(SYSTEM_PROMPT, build_context_prompt(params.query, trace.hits)):
                yield _sse("token", {"text": text})
            yield _sse("done", {})
        except LLMError as e:
            yield _sse("error", {"code": e.code, "message": redact(e.message, secret)})
        except Exception:
            # Deliberately generic: unexpected exception text could carry request details.
            yield _sse("error", {"code": "internal", "message": "Generation failed unexpectedly."})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
