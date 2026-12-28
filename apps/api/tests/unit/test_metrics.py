from app.observability.metrics import BuildInfo, HTTPMetricsRegistry


def test_metrics_registry_renders_prometheus_histogram_and_escapes_build_labels() -> None:
    registry = HTTPMetricsRegistry(
        BuildInfo(
            service='api "primary"',
            version="1.2.3",
            build_sha="abc\\def",
            environment="test",
        ),
        duration_buckets=(0.1, 1.0),
    )
    registry.request_started()
    registry.observe(method="get", route="/teams/{team_id}", status_code=200, duration=0.25)

    rendered_while_active = registry.render()
    registry.request_finished()
    rendered = registry.render()

    assert 'service="api \\"primary\\""' in rendered
    assert 'build_sha="abc\\\\def"' in rendered
    assert "world_cup_api_http_requests_in_flight 1" in rendered_while_active
    assert "world_cup_api_http_requests_in_flight 0" in rendered
    assert (
        'world_cup_api_http_requests_total{method="GET",route="/teams/{team_id}",'
        'status_class="2xx"} 1'
    ) in rendered
    assert (
        'world_cup_api_http_request_duration_seconds_bucket{method="GET",'
        'route="/teams/{team_id}",le="0.1"} 0'
    ) in rendered
    assert (
        'world_cup_api_http_request_duration_seconds_bucket{method="GET",'
        'route="/teams/{team_id}",le="1"} 1'
    ) in rendered


def test_metrics_registry_collapses_untrusted_labels() -> None:
    registry = HTTPMetricsRegistry(BuildInfo("api", "1", "sha", "test"))

    registry.observe(method="ATTACK-1", route="raw-user-path", status_code=999, duration=float("nan"))
    registry.observe(method="ATTACK-2", route="another-user-path", status_code=999, duration=-1)

    rendered = registry.render()
    assert 'method="OTHER",route="__unmatched__",status_class="unknown"} 2' in rendered
    assert "ATTACK-1" not in rendered
    assert "raw-user-path" not in rendered
