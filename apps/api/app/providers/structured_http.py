from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from time import monotonic
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx

from app.providers.base import ProviderContractError, ProviderUnavailableError
from app.schemas.provenance import (
    FetchPlan,
    NormalizedObservationInput,
    ProviderDescriptor,
    ProviderHealthResult,
    ProviderHealthStatus,
    RawFetchEnvelope,
)

SAFE_RESPONSE_HEADERS = frozenset(
    {"cache-control", "content-length", "content-type", "date", "etag", "last-modified"}
)
SENSITIVE_QUERY_PARTS = frozenset({"api_key", "apikey", "key", "password", "secret", "token"})
RETRYABLE_STATUS_CODES = frozenset({408, 425, 429, 500, 502, 503, 504})


class StructuredPayloadParser(Protocol):
    def parse(
        self,
        payload: Any,
        *,
        fetched_at: datetime,
        parser_version: str,
    ) -> Sequence[NormalizedObservationInput]: ...


class OfficialStructuredHttpAdapter:
    """Bounded, JSON-only adapter for an approved official HTTP endpoint.

    This class intentionally has no HTML parser, browser automation, login bypass,
    or discovery crawler. Endpoint approval and license metadata are supplied in the
    descriptor before the provider is enabled.
    """

    def __init__(
        self,
        *,
        descriptor: ProviderDescriptor,
        base_url: str,
        parser: StructuredPayloadParser,
        user_agent: str,
        health_path: str,
        health_query: Mapping[str, str | int | bool] | None = None,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 15.0,
        max_attempts: int = 3,
        max_backoff_seconds: float = 2.0,
        private_headers: Mapping[str, str] | None = None,
        accepted_media_types: frozenset[str] = frozenset({"application/json"}),
        payload_decoder: Callable[[bytes], Any] | None = None,
    ) -> None:
        parsed = urlsplit(base_url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("official provider base_url must be an absolute HTTPS URL")
        if not user_agent.strip() or len(user_agent) < 12:
            raise ValueError("a descriptive provider User-Agent is required")
        if max_attempts < 1 or max_attempts > 5:
            raise ValueError("max_attempts must be between 1 and 5")
        if timeout_seconds <= 0 or timeout_seconds > 60:
            raise ValueError("timeout_seconds must be in (0, 60]")
        if max_backoff_seconds < 0 or max_backoff_seconds > 30:
            raise ValueError("max_backoff_seconds must be in [0, 30]")

        self._descriptor = descriptor
        self._base_url = httpx.URL(base_url.rstrip("/") + "/")
        self._parser = parser
        self._health_path = health_path
        self._health_query = dict(health_query or {})
        self._max_attempts = max_attempts
        self._max_backoff_seconds = max_backoff_seconds
        self._private_headers = dict(private_headers or {})
        self._public_headers = {
            "Accept": ", ".join(sorted(accepted_media_types)),
            "User-Agent": user_agent,
        }
        self._accepted_media_types = accepted_media_types
        self._payload_decoder = payload_decoder or json.loads
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=False,
            headers=self._public_headers,
        )

    @property
    def descriptor(self) -> ProviderDescriptor:
        return self._descriptor

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _approved_url(self, path: str) -> httpx.URL:
        relative_path = path.lstrip("/")
        url = self._base_url.join(relative_path)
        if url.scheme != self._base_url.scheme or url.host != self._base_url.host:
            raise ProviderContractError("fetch escaped the approved provider origin")
        return url

    @staticmethod
    def _validate_public_query(query: Mapping[str, str | int | bool]) -> None:
        for key in query:
            normalized = key.lower().replace("-", "_")
            if normalized in SENSITIVE_QUERY_PARTS or any(
                normalized.endswith(f"_{part}") for part in SENSITIVE_QUERY_PARTS
            ):
                raise ProviderContractError("credentials must not be placed in persisted URLs")

    async def fetch(self, plan: FetchPlan) -> RawFetchEnvelope:
        self._validate_public_query(plan.query)
        url = self._approved_url(plan.path)
        safe_request_headers = {
            key.lower(): value for key, value in plan.conditional_headers.items()
        }
        request_headers = {**self._public_headers, **safe_request_headers, **self._private_headers}
        started = monotonic()
        last_error: httpx.HTTPError | None = None

        for attempt in range(1, self._max_attempts + 1):
            try:
                response = await self._client.get(
                    url,
                    params=plan.query,
                    headers=request_headers,
                )
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt == self._max_attempts:
                    break
                await asyncio.sleep(self._backoff(attempt, retry_after=None))
                continue

            if response.status_code in RETRYABLE_STATUS_CODES and attempt < self._max_attempts:
                await asyncio.sleep(
                    self._backoff(attempt, retry_after=response.headers.get("retry-after"))
                )
                continue

            if response.is_redirect:
                raise ProviderContractError("provider redirects require explicit origin review")

            media_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
            if 200 <= response.status_code < 300 and response.status_code != 204:
                accepted = media_type in self._accepted_media_types or (
                    media_type.endswith("+json")
                    and "application/json" in self._accepted_media_types
                )
                if not accepted:
                    raise ProviderContractError(
                        "structured provider returned an unapproved media type"
                    )

            headers = {
                key.lower(): value
                for key, value in response.headers.items()
                if key.lower() in SAFE_RESPONSE_HEADERS
            }
            return RawFetchEnvelope(
                resource_key=plan.resource_key,
                request_url=str(response.request.url),
                request_method="GET",
                status_code=response.status_code,
                response_headers=headers,
                body=response.content,
                fetched_at=datetime.now(UTC),
                duration_ms=max(0, round((monotonic() - started) * 1000)),
                attempt_count=attempt,
            )

        detail = type(last_error).__name__ if last_error is not None else "unknown transport error"
        raise ProviderUnavailableError(
            f"provider unavailable after {self._max_attempts} bounded attempts: {detail}"
        ) from last_error

    def _backoff(self, attempt: int, *, retry_after: str | None) -> float:
        if retry_after is not None:
            try:
                return min(max(float(retry_after), 0.0), self._max_backoff_seconds)
            except ValueError:
                pass
        return float(min(0.25 * (2 ** (attempt - 1)), self._max_backoff_seconds))

    async def normalize(
        self, envelope: RawFetchEnvelope, *, parser_version: str
    ) -> Sequence[NormalizedObservationInput]:
        if not 200 <= envelope.status_code < 300 or envelope.status_code == 204:
            return ()
        try:
            payload: Any = self._payload_decoder(envelope.body)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise ProviderContractError("provider body could not be decoded") from exc
        return self._parser.parse(
            payload,
            fetched_at=envelope.fetched_at,
            parser_version=parser_version,
        )

    async def healthcheck(self) -> ProviderHealthResult:
        started = monotonic()
        checked_at = datetime.now(UTC)
        try:
            envelope = await self.fetch(
                FetchPlan(
                    resource_key="provider-health",
                    path=self._health_path,
                    query=self._health_query,
                )
            )
        except (ProviderContractError, ProviderUnavailableError) as exc:
            return ProviderHealthResult(
                status=ProviderHealthStatus.UNAVAILABLE,
                checked_at=checked_at,
                latency_ms=max(0, round((monotonic() - started) * 1000)),
                message=str(exc),
            )
        healthy = 200 <= envelope.status_code < 300
        return ProviderHealthResult(
            status=(ProviderHealthStatus.HEALTHY if healthy else ProviderHealthStatus.DEGRADED),
            checked_at=checked_at,
            latency_ms=envelope.duration_ms,
            status_code=envelope.status_code,
            message=None if healthy else "provider returned a non-success status",
        )
