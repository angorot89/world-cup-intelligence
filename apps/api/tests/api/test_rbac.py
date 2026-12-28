from httpx import AsyncClient

from tests.conftest import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    VIEWER_EMAIL,
    VIEWER_PASSWORD,
    bearer_headers,
)


async def test_viewer_cannot_access_admin_users(client: AsyncClient) -> None:
    headers = await bearer_headers(client, VIEWER_EMAIL, VIEWER_PASSWORD)
    response = await client.get("/api/v1/admin/users", headers=headers)
    assert response.status_code == 403
    assert response.json()["code"] == "insufficient_role"


async def test_admin_can_list_and_create_user(client: AsyncClient) -> None:
    headers = await bearer_headers(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    listed = await client.get("/api/v1/admin/users", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["total"] == 2

    created = await client.post(
        "/api/v1/admin/users",
        headers=headers,
        json={
            "email": "analyst@example.com",
            "password": "an analyst password long enough",
            "displayName": "Test Analyst",
            "roles": ["analyst"],
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["displayName"] == "Test Analyst"
    assert created.json()["roles"] == ["analyst"]


async def test_admin_cannot_remove_own_access(client: AsyncClient) -> None:
    headers = await bearer_headers(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    listed = await client.get("/api/v1/admin/users", headers=headers)
    admin = next(item for item in listed.json()["items"] if item["email"] == ADMIN_EMAIL)
    response = await client.patch(
        f"/api/v1/admin/users/{admin['id']}",
        headers=headers,
        json={"isActive": False},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "cannot_remove_own_access"
