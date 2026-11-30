import json

import httpx
import pytest

from app.llm import (
    AnthropicProvider,
    LLMError,
    OpenAICompatProvider,
    redact,
    validate_base_url,
)

KEY = "sk-secret-123"


def sse(*frames: tuple[str | None, dict | str]) -> bytes:
    out = ""
    for event, data in frames:
        if event:
            out += f"event: {event}\n"
        out += f"data: {data if isinstance(data, str) else json.dumps(data)}\n\n"
    return out.encode()


def transport(status: int, body: bytes, seen: list | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, content=body, headers={"content-type": "text/event-stream"})

    return httpx.MockTransport(handler)


async def collect(provider) -> str:
    return "".join([t async for t in provider.stream("sys", "user")])


async def test_openai_compat_streams_deltas_and_sends_auth_and_model():
    seen: list[httpx.Request] = []
    body = sse(
        (None, {"choices": [{"delta": {"role": "assistant"}}]}),
        (None, {"choices": [{"delta": {"content": "Hel"}}]}),
        (None, {"choices": [{"delta": {"content": "lo"}}]}),
        (None, "[DONE]"),
    )
    p = OpenAICompatProvider(
        base_url="http://llm.test/v1/", api_key=KEY, model="m1", transport=transport(200, body, seen)
    )
    assert await collect(p) == "Hello"
    req = seen[0]
    assert str(req.url) == "http://llm.test/v1/chat/completions"
    assert req.headers["authorization"] == f"Bearer {KEY}"
    sent = json.loads(req.content)
    assert sent["model"] == "m1" and sent["stream"] is True
    assert [m["role"] for m in sent["messages"]] == ["system", "user"]


async def test_anthropic_streams_text_deltas_and_sends_headers():
    seen: list[httpx.Request] = []
    body = sse(
        ("message_start", {"type": "message_start"}),
        ("content_block_delta", {"delta": {"type": "text_delta", "text": "Hi "}}),
        ("content_block_delta", {"delta": {"type": "text_delta", "text": "there"}}),
        ("message_stop", {"type": "message_stop"}),
    )
    p = AnthropicProvider(api_key=KEY, model="claude-x", transport=transport(200, body, seen))
    assert await collect(p) == "Hi there"
    req = seen[0]
    assert str(req.url) == "https://api.anthropic.com/v1/messages"
    assert req.headers["x-api-key"] == KEY and req.headers["anthropic-version"]
    sent = json.loads(req.content)
    assert sent["system"] == "sys" and sent["stream"] is True and sent["max_tokens"] > 0


@pytest.mark.parametrize("status", [401, 403])
async def test_bad_key_is_a_clear_error_without_the_key(status):
    for p in (
        OpenAICompatProvider(base_url="http://x/v1", api_key=KEY, model="m", transport=transport(status, f"bad {KEY}".encode())),
        AnthropicProvider(api_key=KEY, model="m", transport=transport(status, f"bad {KEY}".encode())),
    ):
        with pytest.raises(LLMError) as ei:
            await collect(p)
        assert ei.value.code == "bad_key" and KEY not in ei.value.message


async def test_other_http_errors_redact_key_from_provider_body():
    p = OpenAICompatProvider(
        base_url="http://x/v1", api_key=KEY, model="m", transport=transport(500, f"oops {KEY} oops".encode())
    )
    with pytest.raises(LLMError) as ei:
        await collect(p)
    assert ei.value.code == "provider_error" and KEY not in ei.value.message and "500" in ei.value.message


async def test_anthropic_mid_stream_error_event():
    body = sse(
        ("content_block_delta", {"delta": {"text": "part"}}),
        ("error", {"error": {"message": f"overloaded {KEY}"}}),
    )
    p = AnthropicProvider(api_key=KEY, model="m", transport=transport(200, body))
    got = []
    with pytest.raises(LLMError) as ei:
        async for t in p.stream("s", "u"):
            got.append(t)
    assert got == ["part"] and KEY not in ei.value.message


async def test_unreachable_provider():
    def boom(request):
        raise httpx.ConnectError("nope", request=request)

    p = OpenAICompatProvider(
        base_url="http://x/v1", api_key=KEY, model="m", transport=httpx.MockTransport(boom)
    )
    with pytest.raises(LLMError) as ei:
        await collect(p)
    assert ei.value.code == "provider_unreachable" and KEY not in ei.value.message


def test_redact():
    assert redact(f"a {KEY} b", KEY) == "a *** b"
    assert redact("abc", "") == "abc"


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1/v1",
        "https://10.1.2.3/v1",
        "https://192.168.0.5",
        "https://169.254.169.254/latest",
        "https://[::1]/v1",
        "http://1.1.1.1/v1",  # plain http refused when private hosts are not allowed
        "ftp://1.1.1.1",
        "https://user:pw@1.1.1.1/v1",
        "not a url",
    ],
)
def test_base_url_rejected_by_default(url):
    with pytest.raises(LLMError) as ei:
        validate_base_url(url, allow_private=False)
    assert ei.value.code == "bad_base_url"


def test_base_url_public_ok_and_normalised():
    assert validate_base_url("https://1.1.1.1/v1/", allow_private=False) == "https://1.1.1.1/v1"


def test_base_url_private_allowed_when_enabled():
    assert validate_base_url("http://localhost:11434/v1", allow_private=True) == "http://localhost:11434/v1"
    with pytest.raises(LLMError):
        validate_base_url("file:///etc/passwd", allow_private=True)
