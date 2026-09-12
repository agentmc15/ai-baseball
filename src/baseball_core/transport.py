"""Policy-enforced HTTP transport with deterministic offline behavior."""

from __future__ import annotations

import asyncio
import email.utils
import inspect
import json
import re
import time
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping, Protocol, Sequence
from urllib.parse import urljoin, urlparse

import httpx

from .source_registry import load_registry, validate_registry
from .storage import ImmutableRawStore, RawArtifact


class TransportError(RuntimeError):
    pass


class EndpointNotAdmittedError(TransportError):
    pass


class OfflineError(TransportError):
    pass


class RedirectPolicyError(TransportError):
    pass


class ResponseTooLargeError(TransportError):
    pass


class HttpStatusError(TransportError):
    def __init__(self, status_code: int):
        super().__init__(f"HTTP request failed with status {status_code}")
        self.status_code = status_code


@dataclass(frozen=True)
class HttpResponse:
    status_code: int
    headers: Mapping[str, str]
    body: bytes
    url: str


class Network(Protocol):
    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        timeout_seconds: float,
    ) -> HttpResponse: ...


class HttpxNetwork:
    """Production adapter; redirects remain disabled for policy inspection."""

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        timeout_seconds: float,
    ) -> HttpResponse:
        return self.request_limited(
            method,
            url,
            headers=headers,
            timeout_seconds=timeout_seconds,
            max_response_bytes=1024 * 1024 * 1024,
        )

    def request_limited(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        timeout_seconds: float,
        max_response_bytes: int,
        deadline: float | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> HttpResponse:
        effective_deadline = monotonic() + timeout_seconds if deadline is None else deadline
        remaining = min(timeout_seconds, effective_deadline - monotonic())
        if remaining <= 0:
            raise TransportError("request exhausted elapsed-time policy")
        try:
            return asyncio.run(
                self._request_limited_async(
                    method, url, headers=headers, operation_timeout=remaining,
                    max_response_bytes=max_response_bytes, deadline=effective_deadline,
                    monotonic=monotonic,
                )
            )
        except TimeoutError as exc:
            raise TransportError("request exhausted elapsed-time policy during network I/O") from exc

    async def _request_limited_async(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        operation_timeout: float,
        max_response_bytes: int,
        deadline: float,
        monotonic: Callable[[], float],
    ) -> HttpResponse:
        request_headers = httpx.Headers({"Accept-Encoding": "identity"})
        request_headers.update(headers)
        async with asyncio.timeout(operation_timeout):
            async with httpx.AsyncClient(follow_redirects=False, timeout=operation_timeout) as client:
                async with client.stream(method, url, headers=request_headers) as response:
                    declared_size = _parse_content_length(response.headers.get("content-length"))
                    if declared_size is not None and declared_size > max_response_bytes:
                        raise ResponseTooLargeError("declared response size exceeds endpoint policy")
                    wire_body = bytearray()
                    async for chunk in response.aiter_raw():
                        if monotonic() >= deadline:
                            raise TransportError("request exhausted elapsed-time policy while streaming response")
                        wire_body.extend(chunk)
                        if len(wire_body) > max_response_bytes:
                            raise ResponseTooLargeError("wire response body exceeds endpoint policy")
                    if declared_size is not None and len(wire_body) != declared_size:
                        raise TransportError("response body does not match Content-Length")
                    body = _decode_body(
                        bytes(wire_body), response.headers.get("content-encoding"), max_response_bytes
                    )
                    return HttpResponse(
                        status_code=response.status_code,
                        headers=dict(response.headers),
                        body=body,
                        url=str(response.url),
                    )


@dataclass(frozen=True)
class EndpointPolicy:
    source_id: str
    endpoint_id: str
    method: str
    url_template: str
    allowed_hosts: tuple[str, ...]
    max_attempts: int
    max_elapsed_seconds: float
    backoff_seconds: tuple[float, ...]
    honor_retry_after: bool
    stop_on_status: frozenset[int]
    max_response_bytes: int
    redirect_mode: str
    max_redirects: int
    redirect_hosts: tuple[str, ...]
    requests_per_second: float
    burst: int


def _expand_template(template: str) -> list[str]:
    """Expand top-level `{a|b}` alternatives, retaining scalar placeholders."""
    start = template.find("{")
    if start < 0:
        return [template]
    depth = 0
    end = -1
    for index in range(start, len(template)):
        if template[index] == "{":
            depth += 1
        elif template[index] == "}":
            depth -= 1
            if depth == 0:
                end = index
                break
    if end < 0:
        raise ValueError(f"unbalanced endpoint template: {template}")
    content = template[start + 1 : end]
    alternatives: list[str] = []
    parts: list[str] = []
    nested = 0
    last = 0
    for index, character in enumerate(content):
        if character == "{":
            nested += 1
        elif character == "}":
            nested -= 1
        elif character == "|" and nested == 0:
            parts.append(content[last:index])
            last = index + 1
    parts.append(content[last:])
    if len(parts) == 1 and "{" not in content:
        # A scalar placeholder is not an alternative.
        return [template]
    for part in parts:
        alternatives.extend(_expand_template(template[:start] + part + template[end + 1 :]))
    return alternatives


def _template_path_matches(template: str, url: str) -> bool:
    target = urlparse(url)
    for expansion in _expand_template(template):
        template_url = urlparse(expansion)
        escaped = re.escape(template_url.path)
        pattern = re.sub(r"\\\{[^{}]+\\\}", r"[^/?#]+", escaped)
        if re.fullmatch(pattern, target.path):
            return True
    return False


def _lower_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {key.lower(): value for key, value in headers.items()}


def _parse_content_length(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        size = int(value)
    except ValueError as exc:
        raise TransportError("invalid Content-Length response header") from exc
    if size < 0:
        raise TransportError("invalid Content-Length response header")
    return size


def _decode_body(body: bytes, encoding: str | None, limit: int) -> bytes:
    """Decode a bounded wire body while also bounding decompressed expansion."""
    normalized = (encoding or "identity").strip().lower()
    if normalized in {"", "identity"}:
        decoded = body
    elif normalized in {"gzip", "deflate"}:
        window_bits = zlib.MAX_WBITS | 16 if normalized == "gzip" else zlib.MAX_WBITS
        decoder = zlib.decompressobj(window_bits)
        try:
            decoded = decoder.decompress(body, limit + 1)
            if decoder.unconsumed_tail or len(decoded) > limit:
                raise ResponseTooLargeError("decoded response body exceeds endpoint policy")
            decoded += decoder.flush(limit + 1 - len(decoded))
        except zlib.error as exc:
            raise TransportError("invalid or truncated encoded response body") from exc
        if not decoder.eof:
            raise TransportError("invalid or truncated encoded response body")
    else:
        raise TransportError(f"unsupported Content-Encoding: {encoding}")
    if len(decoded) > limit:
        raise ResponseTooLargeError("decoded response body exceeds endpoint policy")
    return decoded


class SourcePolicies:
    def __init__(self, registry: Mapping[str, object]):
        self._policies: dict[tuple[str, str], EndpointPolicy] = {}
        for raw_source in registry.get("sources", []):  # type: ignore[union-attr]
            source = raw_source  # JSON-compatible validated registry
            decision = source["decision"]
            if not decision["enabled"] or decision["status"] not in {
                "admitted_baseline",
                "optional_allowed_import",
            }:
                continue
            if not source["access"].get("runtime_network", False):
                continue
            for endpoint in source.get("endpoints", []):
                if endpoint["method"] == "FILE_IMPORT":
                    continue
                policy = endpoint["policy"]
                retry = policy["retry"]
                redirects = policy["redirects"]
                throttle = policy.get("throttle", {"requests_per_second": 1, "burst": 1})
                value = EndpointPolicy(
                    source_id=source["id"],
                    endpoint_id=endpoint["id"],
                    method=endpoint["method"],
                    url_template=endpoint["url_template"],
                    allowed_hosts=tuple(endpoint["allowed_hosts"]),
                    max_attempts=int(retry["max_attempts"]),
                    max_elapsed_seconds=float(retry["max_elapsed_seconds"]),
                    backoff_seconds=tuple(float(value) for value in retry["backoff_seconds"]),
                    honor_retry_after=bool(retry["honor_retry_after"]),
                    stop_on_status=frozenset(int(value) for value in policy["stop_on_status"]),
                    max_response_bytes=int(policy["max_response_bytes"]),
                    redirect_mode=redirects["mode"],
                    max_redirects=int(redirects["max_redirects"]),
                    redirect_hosts=tuple(redirects["allowed_hosts"]),
                    requests_per_second=float(throttle["requests_per_second"]),
                    burst=int(throttle["burst"]),
                )
                if not 1 <= value.max_attempts <= 5:
                    raise ValueError("transport retries must use one to five attempts")
                if value.max_elapsed_seconds <= 0 or value.max_response_bytes <= 0:
                    raise ValueError("transport elapsed and response bounds must be positive")
                if value.requests_per_second <= 0 or value.burst < 1:
                    raise ValueError("transport throttle must have positive rate and burst")
                if value.max_redirects < 0:
                    raise ValueError("max_redirects cannot be negative")
                self._policies[(value.source_id, value.endpoint_id)] = value

    @classmethod
    def from_file(cls, path: Path) -> "SourcePolicies":
        validate_registry(path)
        return cls(load_registry(path))

    def admit(self, source_id: str, endpoint_id: str, url: str, method: str = "GET") -> EndpointPolicy:
        try:
            policy = self._policies[(source_id, endpoint_id)]
        except KeyError as exc:
            raise EndpointNotAdmittedError(f"endpoint is not admitted: {source_id}/{endpoint_id}") from exc
        parsed = urlparse(url)
        if (
            method != policy.method
            or parsed.scheme != "https"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.hostname not in policy.allowed_hosts
            or parsed.port not in {None, 443}
            or not _template_path_matches(policy.url_template, url)
        ):
            raise EndpointNotAdmittedError(f"URL does not match admitted endpoint: {url}")
        return policy


@dataclass(frozen=True)
class FetchResult:
    artifact: RawArtifact
    payload: bytes
    from_cache: bool
    attempts: int


class PolicyTransport:
    RETRYABLE = frozenset({408, 500, 502, 503, 504})

    def __init__(
        self,
        policies: SourcePolicies,
        store: ImmutableRawStore,
        *,
        network: Network | None = None,
        offline: bool = False,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        timeout_seconds: float = 30,
    ):
        self.policies = policies
        self.store = store
        self.network = network or HttpxNetwork()
        self.offline = offline
        self.now = now
        self.monotonic = monotonic
        self.sleep = sleep
        self.timeout_seconds = timeout_seconds
        self._buckets: dict[tuple[str, str], tuple[float, float]] = {}

    def fetch(
        self,
        source_id: str,
        endpoint_id: str,
        url: str,
        *,
        cache_metadata: str | Path | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> FetchResult:
        policy = self.policies.admit(source_id, endpoint_id, url)
        if cache_metadata is not None:
            artifact = self.store.load(cache_metadata)
            if artifact.source_id != source_id or artifact.request_url != url:
                raise EndpointNotAdmittedError("cached artifact does not match the admitted request")
            return FetchResult(artifact, self.store.read(artifact), True, 0)
        if self.offline:
            raise OfflineError("offline mode requires an explicitly identified verified cache artifact")

        started = self.monotonic()
        attempts = 0
        deadline = started + policy.max_elapsed_seconds
        last_error: Exception | None = None
        while attempts < policy.max_attempts:
            self._remaining(deadline)
            attempts += 1
            try:
                response = self._request_with_redirects(policy, url, headers or {}, deadline)
                self._remaining(deadline)
                self._check_size(response, policy.max_response_bytes)
                if 200 <= response.status_code < 300:
                    lowered = _lower_headers(response.headers)
                    revision = lowered.get("etag") or lowered.get("last-modified") or f"sha256:{__import__('hashlib').sha256(response.body).hexdigest()}"
                    artifact = self.store.put(
                        source_id=source_id,
                        payload=response.body,
                        retrieved_at=self.now(),
                        source_revision=revision,
                        request_url=url,
                        content_type=lowered.get("content-type"),
                    )
                    return FetchResult(artifact, response.body, False, attempts)
                if response.status_code in policy.stop_on_status or response.status_code not in self.RETRYABLE:
                    raise HttpStatusError(response.status_code)
                last_error = HttpStatusError(response.status_code)
                delay = self._retry_delay(policy, attempts, response.headers)
            except TransportError:
                raise
            except Exception as exc:
                last_error = exc
                delay = self._retry_delay(policy, attempts, {})
            if attempts >= policy.max_attempts or delay >= self._remaining(deadline):
                break
            self.sleep(delay)
            self._remaining(deadline)
        raise TransportError(f"request exhausted bounded retry policy after {attempts} attempts") from last_error

    def _request_with_redirects(
        self,
        policy: EndpointPolicy,
        url: str,
        headers: Mapping[str, str],
        deadline: float,
    ) -> HttpResponse:
        current = url
        redirects = 0
        while True:
            self._consume_throttle(policy, deadline)
            remaining = self._remaining(deadline)
            timeout = min(self.timeout_seconds, remaining)
            request_limited = getattr(self.network, "request_limited", None)
            limited_parameters = (
                inspect.signature(request_limited).parameters if callable(request_limited) else {}
            )
            supports_deadline = "deadline" in limited_parameters or any(
                parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in limited_parameters.values()
            )
            if callable(request_limited) and supports_deadline:
                response = request_limited(
                    policy.method,
                    current,
                    headers=headers,
                    timeout_seconds=timeout,
                    max_response_bytes=policy.max_response_bytes,
                    deadline=deadline,
                    monotonic=self.monotonic,
                )
            elif callable(request_limited):
                response = request_limited(
                    policy.method,
                    current,
                    headers=headers,
                    timeout_seconds=timeout,
                    max_response_bytes=policy.max_response_bytes,
                )
            else:
                response = self.network.request(
                    policy.method,
                    current,
                    headers=headers,
                    timeout_seconds=timeout,
                )
            self._remaining(deadline)
            if response.url != current:
                raise RedirectPolicyError("network adapter followed an uninspected redirect")
            self._check_size(response, policy.max_response_bytes)
            if response.status_code not in {301, 302, 303, 307, 308}:
                return response
            lowered = _lower_headers(response.headers)
            location = lowered.get("location")
            if not location:
                raise RedirectPolicyError("redirect response lacks Location")
            redirects += 1
            target = urljoin(current, location)
            parsed = urlparse(target)
            if (
                policy.redirect_mode != "allowlist"
                or redirects > policy.max_redirects
                or parsed.scheme != "https"
                or parsed.hostname not in policy.redirect_hosts
                or parsed.username is not None
                or parsed.password is not None
                or parsed.port not in {None, 443}
            ):
                raise RedirectPolicyError(f"redirect target is not allowed: {target}")
            current = target

    def _consume_throttle(self, policy: EndpointPolicy, deadline: float) -> None:
        """Apply the endpoint's token bucket even to retries and redirects."""
        key = (policy.source_id, policy.endpoint_id)
        now = self.monotonic()
        tokens, last = self._buckets.get(key, (float(policy.burst), now))
        tokens = min(float(policy.burst), tokens + max(0.0, now - last) * policy.requests_per_second)
        if tokens < 1:
            wait = (1 - tokens) / policy.requests_per_second
            if wait >= self._remaining(deadline):
                raise TransportError("request exhausted elapsed-time policy")
            self.sleep(wait)
            observed = self.monotonic()
            self._remaining(deadline)
            now = max(observed, now + wait)
            tokens = min(float(policy.burst), tokens + wait * policy.requests_per_second)
        self._buckets[key] = (tokens - 1, now)

    @staticmethod
    def _check_size(response: HttpResponse, limit: int) -> None:
        lowered = _lower_headers(response.headers)
        declared_size = _parse_content_length(lowered.get("content-length"))
        if declared_size is not None:
            if declared_size > limit:
                raise ResponseTooLargeError("declared response size exceeds endpoint policy")
            if lowered.get("content-encoding", "identity").lower() in {"", "identity"} and len(response.body) != declared_size:
                raise TransportError("response body does not match Content-Length")
        if len(response.body) > limit:
            raise ResponseTooLargeError("response body exceeds endpoint policy")

    def _remaining(self, deadline: float) -> float:
        remaining = deadline - self.monotonic()
        if remaining <= 0:
            raise TransportError("request exhausted elapsed-time policy")
        return remaining

    def _retry_delay(self, policy: EndpointPolicy, attempts: int, headers: Mapping[str, str]) -> float:
        lowered = _lower_headers(headers)
        if policy.honor_retry_after and "retry-after" in lowered:
            value = lowered["retry-after"].strip()
            if value.isdigit():
                return max(0.0, float(value))
            try:
                retry_at = email.utils.parsedate_to_datetime(value).astimezone(timezone.utc)
                return max(0.0, (retry_at - self.now().astimezone(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                pass
        index = min(max(attempts - 1, 0), len(policy.backoff_seconds) - 1)
        return policy.backoff_seconds[index] if policy.backoff_seconds else 0.0
