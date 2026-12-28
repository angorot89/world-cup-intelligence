from __future__ import annotations

import math
import threading
from collections import defaultdict
from dataclasses import dataclass

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

_KNOWN_METHODS = frozenset(
    {"CONNECT", "DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT", "TRACE"}
)
_DEFAULT_DURATION_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)
_UNMATCHED_ROUTE = "__unmatched__"


@dataclass(frozen=True, slots=True)
class BuildInfo:
    service: str
    version: str
    build_sha: str
    environment: str


def _escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _labels(**values: str) -> str:
    return ",".join(f'{key}="{_escape_label(value)}"' for key, value in values.items())


def _method_label(method: str) -> str:
    normalized = method.upper()
    return normalized if normalized in _KNOWN_METHODS else "OTHER"


def _route_label(request: Request) -> str:
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    return template if isinstance(template, str) and template.startswith("/") else _UNMATCHED_ROUTE


def _status_class(status_code: int) -> str:
    return f"{status_code // 100}xx" if 100 <= status_code <= 599 else "unknown"


class HTTPMetricsRegistry:
    """A bounded, process-local Prometheus registry for the API's HTTP surface."""

    def __init__(
        self,
        build_info: BuildInfo,
        *,
        duration_buckets: tuple[float, ...] = _DEFAULT_DURATION_BUCKETS,
    ) -> None:
        if not duration_buckets or any(
            not math.isfinite(bucket) or bucket <= 0 for bucket in duration_buckets
        ):
            raise ValueError("duration buckets must be positive finite values")
        if tuple(sorted(set(duration_buckets))) != duration_buckets:
            raise ValueError("duration buckets must be strictly increasing")

        self._build_info = build_info
        self._duration_buckets = duration_buckets
        self._lock = threading.Lock()
        self._in_flight = 0
        self._requests: defaultdict[tuple[str, str, str], int] = defaultdict(int)
        self._duration_counts: dict[tuple[str, str], list[int]] = {}
        self._duration_sums: defaultdict[tuple[str, str], float] = defaultdict(float)
        self._duration_totals: defaultdict[tuple[str, str], int] = defaultdict(int)

    def request_started(self) -> None:
        with self._lock:
            self._in_flight += 1

    def request_finished(self) -> None:
        with self._lock:
            if self._in_flight <= 0:
                raise RuntimeError("in-flight request count cannot become negative")
            self._in_flight -= 1

    def observe(self, *, method: str, route: str, status_code: int, duration: float) -> None:
        safe_method = _method_label(method)
        safe_route = route if route.startswith("/") else _UNMATCHED_ROUTE
        safe_status = _status_class(status_code)
        safe_duration = max(0.0, duration) if math.isfinite(duration) else 0.0
        duration_key = (safe_method, safe_route)

        with self._lock:
            self._requests[(safe_method, safe_route, safe_status)] += 1
            counts = self._duration_counts.setdefault(
                duration_key, [0] * len(self._duration_buckets)
            )
            for index, upper_bound in enumerate(self._duration_buckets):
                if safe_duration <= upper_bound:
                    counts[index] += 1
            self._duration_sums[duration_key] += safe_duration
            self._duration_totals[duration_key] += 1

    def render(self) -> str:
        with self._lock:
            in_flight = self._in_flight
            requests = tuple(sorted(self._requests.items()))
            duration_counts = {
                key: tuple(counts) for key, counts in sorted(self._duration_counts.items())
            }
            duration_sums = dict(self._duration_sums)
            duration_totals = dict(self._duration_totals)

        build = self._build_info
        lines = [
            "# HELP world_cup_api_build_info Static build and deployment metadata.",
            "# TYPE world_cup_api_build_info gauge",
            (
                "world_cup_api_build_info{"
                + _labels(
                    service=build.service,
                    version=build.version,
                    build_sha=build.build_sha,
                    environment=build.environment,
                )
                + "} 1"
            ),
            "# HELP world_cup_api_http_requests_in_flight Requests currently being handled.",
            "# TYPE world_cup_api_http_requests_in_flight gauge",
            f"world_cup_api_http_requests_in_flight {in_flight}",
            "# HELP world_cup_api_http_requests_total Completed HTTP requests.",
            "# TYPE world_cup_api_http_requests_total counter",
        ]
        for (method, route, status), count in requests:
            lines.append(
                "world_cup_api_http_requests_total{"
                + _labels(method=method, route=route, status_class=status)
                + f"}} {count}"
            )

        lines.extend(
            [
                "# HELP world_cup_api_http_request_duration_seconds HTTP request duration.",
                "# TYPE world_cup_api_http_request_duration_seconds histogram",
            ]
        )
        for (method, route), counts in duration_counts.items():
            labels = {"method": method, "route": route}
            for upper_bound, count in zip(self._duration_buckets, counts, strict=True):
                lines.append(
                    "world_cup_api_http_request_duration_seconds_bucket{"
                    + _labels(**labels, le=f"{upper_bound:g}")
                    + f"}} {count}"
                )
            total = duration_totals[(method, route)]
            lines.append(
                "world_cup_api_http_request_duration_seconds_bucket{"
                + _labels(**labels, le="+Inf")
                + f"}} {total}"
            )
            lines.append(
                "world_cup_api_http_request_duration_seconds_sum{"
                + _labels(**labels)
                + f"}} {duration_sums[(method, route)]:.9g}"
            )
            lines.append(
                "world_cup_api_http_request_duration_seconds_count{"
                + _labels(**labels)
                + f"}} {total}"
            )
        return "\n".join(lines) + "\n"


class HTTPMetricsMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: object, *, registry: HTTPMetricsRegistry) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._registry = registry

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        import time

        started = time.perf_counter()
        self._registry.request_started()
        try:
            response = await call_next(request)
        except Exception:
            self._registry.observe(
                method=request.method,
                route=_route_label(request),
                status_code=500,
                duration=time.perf_counter() - started,
            )
            raise
        else:
            self._registry.observe(
                method=request.method,
                route=_route_label(request),
                status_code=response.status_code,
                duration=time.perf_counter() - started,
            )
            return response
        finally:
            self._registry.request_finished()
