from httpx import AsyncClient


async def test_validation_errors_use_problem_contract(client: AsyncClient) -> None:
    response = await client.post("/api/v1/auth/login", json={"email": "not-an-email"})
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["code"] == "request_validation_failed"
    assert body["requestId"] == response.headers["X-Request-ID"]
    assert body["errors"]


async def test_untrusted_origin_is_rejected(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "viewer@example.com", "password": "does not matter"},
        headers={"Origin": "https://attacker.example"},
    )
    assert response.status_code == 403
    assert response.json()["code"] == "origin_not_allowed"
