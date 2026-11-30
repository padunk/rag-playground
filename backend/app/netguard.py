"""Connect-time SSRF guard for outbound LLM calls.

`validate_base_url` checks a URL when the request is accepted, but the HTTP client resolves the
hostname again when it connects, so a DNS-rebinding host can answer "public" first and "10.0.0.5"
second. This transport closes that gap: it resolves the name itself, rejects non-global addresses
(unless private hosts are allowed) and connects to the exact IP it checked. TLS still verifies the
certificate against the original hostname because only the TCP target changes.
"""

import asyncio
import ipaddress
import socket

import httpcore
import httpx

from app.llm_errors import LLMError


async def resolve_all_checked(host: str, port: int, *, allow_private: bool) -> list[str]:
    """Return every address for `host` (all approved), or raise LLMError('bad_base_url')."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise LLMError("bad_base_url", "Base URL host could not be resolved.") from None
    addrs = [i[4][0].split("%")[0] for i in infos]
    if not addrs:
        raise LLMError("bad_base_url", "Base URL host could not be resolved.")
    if not allow_private and not all(ipaddress.ip_address(a).is_global for a in addrs):
        # Every record must be public: a mixed answer is exactly what a rebinding attack serves.
        raise LLMError("bad_base_url", "Base URL must point to a public host.")
    return list(dict.fromkeys(addrs))  # de-duplicated, resolver order kept


async def resolve_checked(host: str, port: int, *, allow_private: bool) -> str:
    """The first approved address for `host`."""
    return (await resolve_all_checked(host, port, allow_private=allow_private))[0]


class _GuardedBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, allow_private: bool) -> None:
        self._allow_private = allow_private
        self._inner = httpcore.AnyIOBackend()

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        last: Exception | None = None
        # Try each approved address in order (e.g. fall back from an unroutable IPv6 to IPv4).
        for ip in await resolve_all_checked(host, port, allow_private=self._allow_private):
            try:
                return await self._inner.connect_tcp(
                    ip, port, timeout=timeout, local_address=local_address, socket_options=socket_options
                )
            except httpcore.ConnectError as e:
                last = e
        raise last or httpcore.ConnectError("no address to connect to")

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise LLMError("bad_base_url", "Unix sockets are not allowed.")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class GuardedTransport(httpx.AsyncHTTPTransport):
    """An httpx transport whose connections go only to addresses `resolve_all_checked` approved.

    Environment proxies are intentionally not honoured: connecting through a proxy would make the
    proxy, not the checked address, the real target.
    """

    def __init__(self, *, allow_private: bool) -> None:
        super().__init__()
        # httpx exposes no hook for a custom network backend, so rebuild its pool with ours.
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(),  # same certifi bundle httpx uses
            max_connections=10,
            network_backend=_GuardedBackend(allow_private),
        )
