from __future__ import annotations

import asyncio
import gzip
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from baseball_core.storage import CorruptArtifactError, ImmutableRawStore
from baseball_core.transport import (
    EndpointNotAdmittedError,
    HttpResponse,
    HttpxNetwork,
    HttpStatusError,
    OfflineError,
    PolicyTransport,
    RedirectPolicyError,
    ResponseTooLargeError,
    SourcePolicies,
    TransportError,
)


def _registry(
    *,
    redirect_mode: str = "deny",
    max_bytes: int = 16,
    requests_per_second: float = 1000,
    burst: int = 3,
    max_elapsed_seconds: float = 10,
) -> dict[str, object]:
    return {"sources": [{
        "id": "official", "decision": {"enabled": True, "status": "admitted_baseline"},
        "access": {"runtime_network": True},
        "endpoints": [{
            "id": "sports", "method": "GET", "url_template": "https://stats.example/api/v1/{sports|teams/{teamId}}",
            "allowed_hosts": ["stats.example"],
            "policy": {
                "throttle": {"requests_per_second": requests_per_second, "burst": burst},
                "retry": {"max_attempts": 3, "max_elapsed_seconds": max_elapsed_seconds, "backoff_seconds": [0, 0], "honor_retry_after": True},
                "stop_on_status": [400, 401, 403, 404, 413, 429], "max_response_bytes": max_bytes,
                "redirects": {"mode": redirect_mode, "max_redirects": 1, "allowed_hosts": ["cdn.example"]},
            },
        }],
    }]}


class FakeNetwork:
    def __init__(self, responses: list[HttpResponse | BaseException]):
        self.responses = responses
        self.calls: list[str] = []

    def request(self, method: str, url: str, *, headers: dict[str, str], timeout_seconds: float) -> HttpResponse:
        self.calls.append(url)
        result = self.responses.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result


def _transport(platform_root: Path, network: FakeNetwork, **changes: object) -> PolicyTransport:
    return PolicyTransport(SourcePolicies(_registry(**changes)), ImmutableRawStore(platform_root), network=network, now=lambda: datetime(2024, 1, 1, tzinfo=timezone.utc), sleep=lambda _: None)


def test_only_exact_admitted_https_endpoint_can_fetch(platform_root: Path) -> None:
    network = FakeNetwork([])
    transport = _transport(platform_root, network)
    for url in ["http://stats.example/api/v1/sports", "https://evil.example/api/v1/sports", "https://stats.example/api/v1/private"]:
        with pytest.raises(EndpointNotAdmittedError):
            transport.fetch("official", "sports", url)
    assert network.calls == []


def test_denial_is_not_retried_and_retryable_failure_is_bounded(platform_root: Path) -> None:
    denied = FakeNetwork([HttpResponse(403, {}, b"no", "https://stats.example/api/v1/sports")])
    with pytest.raises(HttpStatusError):
        _transport(platform_root, denied).fetch("official", "sports", "https://stats.example/api/v1/sports")
    assert len(denied.calls) == 1
    failing = FakeNetwork([OSError("down"), OSError("down"), OSError("down")])
    with pytest.raises(Exception, match="bounded retry"):
        _transport(platform_root, failing).fetch("official", "sports", "https://stats.example/api/v1/sports")
    assert len(failing.calls) == 3


def test_declared_and_actual_response_sizes_are_checked(platform_root: Path) -> None:
    declared = FakeNetwork([HttpResponse(200, {"Content-Length": "17"}, b"x", "https://stats.example/api/v1/sports")])
    with pytest.raises(ResponseTooLargeError):
        _transport(platform_root, declared).fetch("official", "sports", "https://stats.example/api/v1/sports")
    actual = FakeNetwork([HttpResponse(200, {}, b"x" * 17, "https://stats.example/api/v1/sports")])
    with pytest.raises(ResponseTooLargeError):
        _transport(platform_root, actual).fetch("official", "sports", "https://stats.example/api/v1/sports")


def test_truncated_identity_response_is_rejected(platform_root: Path) -> None:
    truncated = FakeNetwork([HttpResponse(200, {"Content-Length": "10"}, b"x", "https://stats.example/api/v1/sports")])
    with pytest.raises(TransportError, match="does not match Content-Length"):
        _transport(platform_root, truncated).fetch("official", "sports", "https://stats.example/api/v1/sports")
    assert len(truncated.calls) == 1


class _StreamResponse:
    def __init__(
        self,
        body_chunks: list[bytes],
        headers: dict[str, str],
        *,
        clock: "_Clock | None" = None,
        seconds_per_chunk: float = 0,
        delay_per_chunk: float = 0,
        enter_delay: float = 0,
    ):
        self.body_chunks = body_chunks
        self.headers = headers
        self.clock = clock
        self.seconds_per_chunk = seconds_per_chunk
        self.delay_per_chunk = delay_per_chunk
        self.enter_delay = enter_delay
        self.status_code = 200
        self.url = "https://stats.example/api/v1/sports"
        self.chunks_read = 0
        self.closed = False

    async def __aenter__(self) -> "_StreamResponse":
        try:
            if self.enter_delay:
                await asyncio.sleep(self.enter_delay)
            return self
        except asyncio.CancelledError:
            self.closed = True
            raise

    async def __aexit__(self, *_: object) -> None:
        self.closed = True

    async def aiter_raw(self):
        for chunk in self.body_chunks:
            if self.delay_per_chunk:
                await asyncio.sleep(self.delay_per_chunk)
            self.chunks_read += 1
            if self.clock is not None:
                self.clock.value += self.seconds_per_chunk
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


class _StreamClient:
    def __init__(self, response: _StreamResponse, *, enter_delay: float = 0, **_: object):
        self.response = response
        self.enter_delay = enter_delay
        self.closed = False

    async def __aenter__(self) -> "_StreamClient":
        if self.enter_delay:
            await asyncio.sleep(self.enter_delay)
        return self

    async def __aexit__(self, *_: object) -> None:
        self.closed = True

    def stream(self, *_: object, **__: object) -> _StreamResponse:
        return self.response


def test_httpx_network_streams_wire_bytes_and_closes_oversized_response(monkeypatch: pytest.MonkeyPatch) -> None:
    response = _StreamResponse([b"1234", b"5678"], {})
    monkeypatch.setattr("baseball_core.transport.httpx.AsyncClient", lambda **kwargs: _StreamClient(response, **kwargs))
    with pytest.raises(ResponseTooLargeError):
        HttpxNetwork().request_limited("GET", response.url, headers={}, timeout_seconds=1, max_response_bytes=5)
    assert response.chunks_read == 2
    assert response.closed


def test_httpx_network_checks_wire_length_and_decoded_expansion(monkeypatch: pytest.MonkeyPatch) -> None:
    truncated = _StreamResponse([b"x"], {"content-length": "10"})
    monkeypatch.setattr("baseball_core.transport.httpx.AsyncClient", lambda **kwargs: _StreamClient(truncated, **kwargs))
    with pytest.raises(TransportError, match="does not match Content-Length"):
        HttpxNetwork().request_limited("GET", truncated.url, headers={}, timeout_seconds=1, max_response_bytes=20)

    compressed = gzip.compress(b"x" * 100)
    expanded = _StreamResponse([compressed], {"content-length": str(len(compressed)), "content-encoding": "gzip"})
    monkeypatch.setattr("baseball_core.transport.httpx.AsyncClient", lambda **kwargs: _StreamClient(expanded, **kwargs))
    with pytest.raises(ResponseTooLargeError, match="decoded"):
        HttpxNetwork().request_limited("GET", expanded.url, headers={}, timeout_seconds=1, max_response_bytes=len(compressed))


def test_httpx_stream_stops_at_absolute_deadline_without_consuming_remaining_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = _StreamResponse([b"a", b"never"], {}, delay_per_chunk=0.03)
    client = _StreamClient(response)
    monkeypatch.setattr("baseball_core.transport.httpx.AsyncClient", lambda **kwargs: client)
    started = time.monotonic()
    with pytest.raises(TransportError, match="during network I/O"):
        HttpxNetwork().request_limited(
            "GET", response.url, headers={}, timeout_seconds=1, max_response_bytes=20,
            deadline=started + 0.05,
        )
    assert time.monotonic() - started < 0.12
    assert response.chunks_read == 1
    assert response.closed
    assert client.closed


def test_httpx_deadline_cancels_blocked_response_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    response = _StreamResponse([b"never"], {}, enter_delay=0.12)
    client = _StreamClient(response)
    monkeypatch.setattr("baseball_core.transport.httpx.AsyncClient", lambda **kwargs: client)
    started = time.monotonic()
    with pytest.raises(TransportError, match="during network I/O"):
        HttpxNetwork().request_limited(
            "GET", response.url, headers={}, timeout_seconds=1, max_response_bytes=20,
            deadline=started + 0.02,
        )
    assert time.monotonic() - started < 0.08
    assert response.chunks_read == 0
    assert response.closed
    assert client.closed


def test_redirects_are_checked_before_following(platform_root: Path) -> None:
    denied = FakeNetwork([HttpResponse(302, {"Location": "https://cdn.example/data"}, b"", "https://stats.example/api/v1/sports")])
    with pytest.raises(RedirectPolicyError):
        _transport(platform_root, denied).fetch("official", "sports", "https://stats.example/api/v1/sports")
    evil = FakeNetwork([HttpResponse(302, {"Location": "https://evil.example/data"}, b"", "https://stats.example/api/v1/sports")])
    with pytest.raises(RedirectPolicyError):
        _transport(platform_root, evil, redirect_mode="allowlist").fetch("official", "sports", "https://stats.example/api/v1/sports")
    assert len(evil.calls) == 1


class _Clock:
    def __init__(self) -> None:
        self.value = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.value

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.value += seconds


class _TimedNetwork(FakeNetwork):
    def __init__(self, responses: list[HttpResponse | BaseException], clock: _Clock, durations: list[float]):
        super().__init__(responses)
        self.clock = clock
        self.durations = durations
        self.call_times: list[float] = []
        self.timeouts: list[float] = []

    def request(self, method: str, url: str, *, headers: dict[str, str], timeout_seconds: float) -> HttpResponse:
        self.call_times.append(self.clock.value)
        self.timeouts.append(timeout_seconds)
        self.clock.value += self.durations.pop(0)
        return super().request(method, url, headers=headers, timeout_seconds=timeout_seconds)


def test_throttle_applies_across_fetches_retries_and_redirects(platform_root: Path) -> None:
    clock = _Clock()
    start = "https://stats.example/api/v1/sports"
    redirect = "https://cdn.example/data"
    network = _TimedNetwork([
        HttpResponse(503, {}, b"", start),
        HttpResponse(302, {"Location": redirect}, b"", start),
        HttpResponse(200, {}, b"ok", redirect),
        HttpResponse(200, {}, b"ok", start),
    ], clock, [0, 0, 0, 0])
    transport = PolicyTransport(
        SourcePolicies(_registry(redirect_mode="allowlist", requests_per_second=2, burst=1)),
        ImmutableRawStore(platform_root), network=network, monotonic=clock.monotonic,
        now=lambda: datetime(2024, 1, 1, tzinfo=timezone.utc), sleep=clock.sleep,
    )
    assert transport.fetch("official", "sports", start).attempts == 2
    transport.fetch("official", "sports", start)
    assert network.call_times == [0.0, 0.5, 1.0, 1.5]


def test_redirect_chain_uses_one_elapsed_deadline(platform_root: Path) -> None:
    clock = _Clock()
    start = "https://stats.example/api/v1/sports"
    redirect = "https://cdn.example/data"
    network = _TimedNetwork([
        HttpResponse(302, {"Location": redirect}, b"", start),
        HttpResponse(200, {}, b"ok", redirect),
    ], clock, [9, 2])
    transport = PolicyTransport(
        SourcePolicies(_registry(redirect_mode="allowlist", max_elapsed_seconds=10)),
        ImmutableRawStore(platform_root), network=network, monotonic=clock.monotonic,
        now=lambda: datetime(2024, 1, 1, tzinfo=timezone.utc), sleep=clock.sleep,
    )
    with pytest.raises(TransportError, match="elapsed-time policy"):
        transport.fetch("official", "sports", start)
    assert network.timeouts == [10, 1]


def test_cancellation_is_never_converted_to_a_retry(platform_root: Path) -> None:
    network = FakeNetwork([KeyboardInterrupt()])
    with pytest.raises(KeyboardInterrupt):
        _transport(platform_root, network).fetch("official", "sports", "https://stats.example/api/v1/sports")
    assert len(network.calls) == 1


def test_offline_never_calls_network_and_cache_is_verified(platform_root: Path) -> None:
    store = ImmutableRawStore(platform_root)
    artifact = store.put(source_id="official", payload=b"cached", retrieved_at=datetime(2024, 1, 1, tzinfo=timezone.utc), source_revision="v1", request_url="https://stats.example/api/v1/sports")
    network = FakeNetwork([])
    transport = PolicyTransport(SourcePolicies(_registry()), store, network=network, offline=True)
    assert transport.fetch("official", "sports", artifact.request_url, cache_metadata=artifact.metadata_path).payload == b"cached"
    with pytest.raises(OfflineError):
        transport.fetch("official", "sports", artifact.request_url)
    assert network.calls == []
    (platform_root / artifact.payload_path).write_bytes(b"corrupt")
    with pytest.raises(CorruptArtifactError):
        transport.fetch("official", "sports", artifact.request_url, cache_metadata=artifact.metadata_path)
