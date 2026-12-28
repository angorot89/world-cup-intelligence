from __future__ import annotations

import re
import secrets
import time
import uuid
from dataclasses import dataclass

import structlog
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
TRACEPARENT_PATTERN = re.compile(
    r"^(?P<version>[0-9a-fA-F]{2})-"
    r"(?P<trace_id>[0-9a-fA-F]{32})-"
    r"(?P<parent_id>[0-9a-fA-F]{16})-"
    r"(?P<trace_flags>[0-9a-fA-F]{2})$"
)
logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class TraceContext:
    trace_id: str
    span_id: str
    parent_span_id: str | None
    trace_flags: str


def trace_context_from_header(header: str) -> TraceContext:
    match = TRACEPARENT_PATTERN.fullmatch(header.strip())
    valid = (
        match is not None
        and match.group("version").lower() == "00"
        and match.group("trace_id") != "0" * 32
        and match.group("parent_id") != "0" * 16
    )
    if valid and match is not None:
        trace_id = match.group("trace_id").lower()
        parent_span_id = match.group("parent_id").lower()
        trace_flags = match.group("trace_flags").lower()
    else:
        trace_id = secrets.token_hex(16)
        parent_span_id = None
        trace_flags = "00"
    return TraceContext(
        trace_id=trace_id,
        span_id=secrets.token_hex(8),
        parent_span_id=parent_span_id,
        trace_flags=trace_flags,
    )


class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        supplied = request.headers.get("X-Request-ID", "")
        request_id = supplied if REQUEST_ID_PATTERN.fullmatch(supplied) else str(uuid.uuid4())
        trace = trace_context_from_header(request.headers.get("traceparent", ""))
        request.state.request_id = request_id
        request.state.trace_id = trace.trace_id
        request.state.span_id = trace.span_id
        context_tokens = structlog.contextvars.bind_contextvars(
            request_id=request_id,
            trace_id=trace.trace_id,
            span_id=trace.span_id,
        )
        started = time.perf_counter()
        try:
            response = await call_next(request)
            duration_ms = round((time.perf_counter() - started) * 1000, 3)
            response.headers["X-Request-ID"] = request_id
            await logger.ainfo(
                "request.complete",
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_ms=duration_ms,
                trace_flags=trace.trace_flags,
                parent_span_id=trace.parent_span_id,
            )
            return response
        finally:
            structlog.contextvars.reset_contextvars(**context_tokens)
