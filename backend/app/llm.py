"""BYO-LLM providers (D9). Keys live only in these objects' memory: never logged, never persisted."""

import ipaddress
import json
import os
import socket
from collections.abc import AsyncIterator
from typing import Protocol
from urllib.parse import urlsplit

import httpx

from app.llm_errors import LLMError
from app.netguard import GuardedTransport

OPENAI_DEFAULT_BASE = "https://api.openai.com/v1"
ANTHROPIC_BASE = "https://api.anthropic.com/v1"
ANTHROPIC_VERSION = "2023-06-01"
MAX_OUTPUT_TOKENS = 4096  # generous: reasoning models spend part of it on hidden thinking
TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=10.0, pool=10.0)
MAX_ERROR_CHARS = 300

SYSTEM_PROMPT = (
    "You answer questions using ONLY the numbered context passages provided. "
    "Cite passages like [1] or [2]. If the passages do not contain the answer, say you "
    "cannot answer from the provided documents instead of guessing."
)


class LLMProvider(Protocol):
    name: str

    def stream(self, system: str, user: str) -> AsyncIterator[str]:
        """Yield answer text deltas."""
        ...


def redact(text: str, secret: str) -> str:
    return text.replace(secret, "***") if secret else text


def allow_private_hosts() -> bool:
    return os.environ.get("ALLOW_PRIVATE_LLM_HOSTS") == "1"


def validate_base_url(url: str, *, allow_private: bool) -> str:
    """Reject non-http(s) URLs and, unless allowed, hosts that resolve to non-public addresses (SSRF)."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise LLMError("bad_base_url", "Base URL must be an http(s) URL.")
    if parts.username or parts.password:
        raise LLMError("bad_base_url", "Base URL must not contain credentials.")
    try:
        port = parts.port
    except ValueError:
        raise LLMError("bad_base_url", "Base URL has an invalid port.") from None
    if not allow_private:
        if parts.scheme != "https":
            raise LLMError("bad_base_url", "Base URL must use https.")
        try:
            infos = socket.getaddrinfo(parts.hostname, port or 443, proto=socket.IPPROTO_TCP)
        except socket.gaierror:
            raise LLMError("bad_base_url", "Base URL host could not be resolved.") from None
        for info in infos:
            ip = ipaddress.ip_address(info[4][0].split("%")[0])
            if not ip.is_global:
                raise LLMError("bad_base_url", "Base URL must point to a public host.")
    return url.strip().rstrip("/")


async def _sse_data(resp: httpx.Response) -> AsyncIterator[tuple[str, str]]:
    """Yield (event, data) pairs from a provider SSE body."""
    event, data = "message", []
    async for line in resp.aiter_lines():
        if line == "":
            if data:
                yield event, "\n".join(data)
            event, data = "message", []
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
    if data:
        yield event, "\n".join(data)


async def _raise_for_status(resp: httpx.Response, secret: str) -> None:
    if resp.status_code < 400:
        return
    body = (await resp.aread()).decode("utf-8", "replace")[:MAX_ERROR_CHARS]
    if resp.status_code in (401, 403):
        raise LLMError("bad_key", "The provider rejected the API key. Check the key and try again.")
    if resp.status_code == 404:
        raise LLMError("provider_error", "Provider returned 404. Check the model name and base URL.")
    if resp.status_code == 429:
        raise LLMError("rate_limited", "The provider rate-limited the request. Try again shortly.")
    raise LLMError("provider_error", redact(f"Provider error (HTTP {resp.status_code}): {body}", secret))


class OpenAICompatProvider:
    name = "openai_compatible"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._key = api_key
        self._model = model
        self._transport = transport

    async def stream(self, system: str, user: str) -> AsyncIterator[str]:
        # OpenAI's newer models reject `max_tokens`; OpenAI-compatible servers (Ollama, vLLM, ...) expect it.
        limit = "max_completion_tokens" if urlsplit(self._base).hostname == "api.openai.com" else "max_tokens"
        body = {
            "model": self._model,
            limit: MAX_OUTPUT_TOKENS,
            "stream": True,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        headers = {"Authorization": f"Bearer {self._key}"}
        finished = False
        try:
            # A fresh guarded transport per call: the client closes it on exit and stream() may run many times.
            transport = self._transport or GuardedTransport(allow_private=allow_private_hosts())
            async with httpx.AsyncClient(timeout=TIMEOUT, transport=transport, follow_redirects=False) as client:
                async with client.stream(
                    "POST", f"{self._base}/chat/completions", json=body, headers=headers
                ) as resp:
                    await _raise_for_status(resp, self._key)
                    async for _, data in _sse_data(resp):
                        if data.strip() == "[DONE]":
                            finished = True
                            break
                        try:
                            obj = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(obj, dict):
                            continue
                        if err := obj.get("error"):
                            msg = err.get("message") if isinstance(err, dict) else str(err)
                            raise LLMError("provider_error", redact(str(msg)[:MAX_ERROR_CHARS], self._key))
                        for choice in obj.get("choices") or []:
                            text = (choice.get("delta") or {}).get("content")
                            if text:
                                yield text
                            reason = choice.get("finish_reason")
                            if reason == "length":
                                raise LLMError("truncated", "The answer was cut off at the token limit. Reasoning models can use it up before answering; try a non-reasoning model.")
                            if reason:
                                finished = True
                if not finished:
                    raise LLMError("provider_error", "The provider ended the stream before the answer finished.")
        except httpx.HTTPError as e:
            raise LLMError("provider_unreachable", redact(f"Could not reach the provider: {type(e).__name__}", self._key)) from None


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = ANTHROPIC_BASE,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._key = api_key
        self._model = model
        self._base = base_url.rstrip("/")
        self._transport = transport

    async def stream(self, system: str, user: str) -> AsyncIterator[str]:
        body = {
            "model": self._model,
            "max_tokens": MAX_OUTPUT_TOKENS,
            "stream": True,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        headers = {"x-api-key": self._key, "anthropic-version": ANTHROPIC_VERSION}
        try:
            transport = self._transport or GuardedTransport(allow_private=False)
            async with httpx.AsyncClient(timeout=TIMEOUT, transport=transport, follow_redirects=False) as client:
                async with client.stream(
                    "POST", f"{self._base}/messages", json=body, headers=headers
                ) as resp:
                    await _raise_for_status(resp, self._key)
                    async for event, data in _sse_data(resp):
                        try:
                            obj = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(obj, dict):
                            continue
                        if event == "content_block_delta":
                            text = (obj.get("delta") or {}).get("text")
                            if text:
                                yield text
                        elif event == "error":
                            msg = (obj.get("error") or {}).get("message", "unknown error")
                            raise LLMError("provider_error", redact(str(msg)[:MAX_ERROR_CHARS], self._key))
                        elif event == "message_delta" and (obj.get("delta") or {}).get("stop_reason") == "max_tokens":
                            raise LLMError("truncated", "The answer was cut off at the token limit. Reasoning models can use it up before answering; try a non-reasoning model.")
                        elif event == "message_stop":
                            return
                    raise LLMError("provider_error", "The provider ended the stream before the answer finished.")
        except httpx.HTTPError as e:
            raise LLMError("provider_unreachable", redact(f"Could not reach the provider: {type(e).__name__}", self._key)) from None


def build_context_prompt(question: str, hits: list) -> str:
    blocks = [f"[{i}] ({h.file_name}, chunk {h.chunk_index})\n{h.text}" for i, h in enumerate(hits, 1)]
    return "Context passages:\n\n" + "\n\n".join(blocks) + f"\n\nQuestion: {question}"
