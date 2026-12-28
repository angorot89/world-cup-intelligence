from httpx import AsyncClient


async def test_liveness_does_not_require_dependencies(client: AsyncClient) -> None:
    response = await client.get("/health/live")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.headers["X-Request-ID"]


async def test_readiness_reports_database_redis_and_migrations(client: AsyncClient) -> None:
    response = await client.get("/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["redis"]["status"] == "ok"
    assert body["checks"]["migrations"]["status"] == "skipped"


async def test_readiness_redacts_dependency_failure(
    client: AsyncClient, application: object
) -> None:
    async def fail_ping() -> bool:
        raise OSError("redis://secret-password@internal-host")

    application.state.redis.ping = fail_ping  # type: ignore[attr-defined]
    response = await client.get("/health/ready")
    assert response.status_code == 503
    redis_check = response.json()["checks"]["redis"]
    assert redis_check["status"] == "error"
    assert redis_check["latencyMs"] >= 0
    assert "secret-password" not in response.text
