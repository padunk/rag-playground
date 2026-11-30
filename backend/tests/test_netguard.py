import asyncio
import socket

import pytest

import app.netguard as netguard
from app.llm import LLMError, OpenAICompatProvider

KEY = "sk-guard-key"


def fake_dns(monkeypatch, answers: list[list[str]]):
    """Each lookup returns the next answer, like a hostile resolver that changes its mind."""
    calls = iter(answers)

    async def getaddrinfo(self, host, port, **kw):
        ips = next(calls)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]

    monkeypatch.setattr(asyncio.get_running_loop().__class__, "getaddrinfo", getaddrinfo)


async def test_private_address_is_refused_at_connect_time(monkeypatch):
    fake_dns(monkeypatch, [["10.0.0.5"]])
    with pytest.raises(LLMError) as e:
        await netguard.resolve_checked("evil.example", 443, allow_private=False)
    assert e.value.code == "bad_base_url"


async def test_mixed_public_and_private_answers_are_refused(monkeypatch):
    fake_dns(monkeypatch, [["1.1.1.1", "169.254.169.254"]])
    with pytest.raises(LLMError):
        await netguard.resolve_checked("evil.example", 443, allow_private=False)


async def test_private_allowed_when_configured(monkeypatch):
    fake_dns(monkeypatch, [["127.0.0.1"]])
    assert await netguard.resolve_checked("localhost", 11434, allow_private=True) == "127.0.0.1"


async def test_rebinding_host_is_blocked_when_the_client_connects(monkeypatch):
    """validate_base_url saw a public address; by the time httpx connects the name points inside."""
    fake_dns(monkeypatch, [["10.0.0.5"]])
    monkeypatch.delenv("ALLOW_PRIVATE_LLM_HOSTS", raising=False)
    p = OpenAICompatProvider(base_url="https://rebind.example/v1", api_key=KEY, model="m")
    with pytest.raises(LLMError) as e:
        async for _ in p.stream("s", "u"):
            pass
    assert e.value.code == "bad_base_url" and KEY not in e.value.message


async def test_guarded_transport_connects_to_the_checked_ip_with_original_host(monkeypatch):
    """End to end over a real socket: the name resolves (via our check) to loopback, Host header intact."""
    seen: list[bytes] = []

    async def serve(reader, writer):
        seen.append(await reader.readuntil(b"\r\n\r\n"))
        body = (
            'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
            'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
            "data: [DONE]\n\n"
        ).encode()
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n"
            + f"Content-Length: {len(body)}\r\n\r\n".encode()
            + body
        )
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    fake_dns(monkeypatch, [["127.0.0.1"]])
    monkeypatch.setenv("ALLOW_PRIVATE_LLM_HOSTS", "1")
    try:
        p = OpenAICompatProvider(base_url=f"http://llm.internal:{port}/v1", api_key=KEY, model="m")
        out = [t async for t in p.stream("s", "u")]
    finally:
        server.close()
    assert out == ["hi"]
    assert f"Host: llm.internal:{port}".encode() in seen[0]


async def test_falls_back_to_the_next_approved_address(monkeypatch):
    import httpcore

    tried: list[str] = []

    class Inner:
        async def connect_tcp(self, ip, port, **kw):
            tried.append(ip)
            if ip == "2606:4700::1":
                raise httpcore.ConnectError("no ipv6 route")
            return "stream"

    fake_dns(monkeypatch, [["2606:4700::1", "1.1.1.1"]])
    backend = netguard._GuardedBackend(allow_private=False)
    backend._inner = Inner()
    assert await backend.connect_tcp("api.example", 443) == "stream"
    assert tried == ["2606:4700::1", "1.1.1.1"]


def test_transport_really_uses_the_guarded_backend():
    t = netguard.GuardedTransport(allow_private=False)
    assert isinstance(t._pool._network_backend, netguard._GuardedBackend)
