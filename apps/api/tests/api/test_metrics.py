from typing import Any

from httpx import AsyncClient

from app.middleware import request_id as request_id_module
from app.middleware.request_id import trace_context_from_header


async def test_metrics_endpoint_exposes_build_and_bounded_http_metrics(
    client: AsyncClient,
) -> None:
    health = await client.get("/health/live")
    missing = await client.get("/this/raw/path/must/not/become/a/label")
    response = await client.get("/metrics")

    assert health.status_code == 200
    assert missing.status_code == 404
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/plain; version=0.0.4; charset=utf-8"
    assert "world_cup_api_build_info{" in response.text
    assert 'environment="test"' in response.text
    assert 'method="GET",route="/health/live",status_class="2xx"} 1' in response.text
    assert 'method="GET",route="__unmatched__",status_class="4xx"} 1' in response.text
    assert "/this/raw/path" not in response.text


async def test_valid_traceparent_is_correlated_and_malformed_value_is_not_logged(
    client: AsyncClient,
    monkeypatch: Any,
) -> None:
    events: list[dict[str, Any]] = []

    class CapturingLogger:
        async def ainfo(self, event: str, **values: Any) -> None:
            events.append({"event": event, **values})

    monkeypatch.setattr(request_id_module, "logger", CapturingLogger())
    valid_trace_id = "0af7651916cd43dd8448eb211c80319c"
    valid_parent_id = "b7ad6b7169203331"
    valid = f"00-{valid_trace_id}-{valid_parent_id}-01"

    valid_response = await client.get("/health/live", headers={"traceparent": valid})
    malformed_response = await client.get(
        "/health/live", headers={"traceparent": "00-secret-not-a-valid-trace"}
    )

    assert valid_response.status_code == malformed_response.status_code == 200
    assert events[0]["parent_span_id"] == valid_parent_id
    assert events[0]["trace_flags"] == "01"
    assert events[1]["parent_span_id"] is None
    assert "secret" not in repr(events)


def test_traceparent_parser_rejects_reserved_version_and_zero_identifiers() -> None:
    invalid_headers = (
        "ff-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01",
        "00-00000000000000000000000000000000-b7ad6b7169203331-01",
        "00-0af7651916cd43dd8448eb211c80319c-0000000000000000-01",
    )

    for header in invalid_headers:
        context = trace_context_from_header(header)
        assert context.parent_span_id is None
        assert context.trace_id not in header
