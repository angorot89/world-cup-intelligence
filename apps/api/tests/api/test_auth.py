from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.models.audit import AuditEvent
from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD


async def test_me_requires_authentication(client: AsyncClient) -> None:
    response = await client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["code"] == "authentication_required"


async def test_cookie_login_me_and_logout_require_csrf(client: AsyncClient) -> None:
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL.upper(), "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200, login.text
    assert login.json()["user"]["roles"] == ["admin"]
    set_cookie_headers = login.headers.get_list("set-cookie")
    access_cookie = next(value for value in set_cookie_headers if value.startswith("wc_access="))
    refresh_cookie = next(value for value in set_cookie_headers if value.startswith("wc_refresh="))
    assert "HttpOnly" in access_cookie
    assert "HttpOnly" in refresh_cookie
    assert client.cookies.get("wc_csrf")

    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["email"] == ADMIN_EMAIL

    blocked_logout = await client.post("/api/v1/auth/logout")
    assert blocked_logout.status_code == 403
    assert blocked_logout.json()["code"] == "csrf_validation_failed"

    logout = await client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": client.cookies.get("wc_csrf") or ""},
    )
    assert logout.status_code == 200
    assert logout.json()["status"] == "logged_out"


async def test_bearer_login_and_me(client: AsyncClient) -> None:
    token = await client.post(
        "/api/v1/auth/token",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert token.status_code == 200, token.text
    access_token = token.json()["accessToken"]
    me = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert me.status_code == 200
    assert me.json()["user"]["roles"] == ["admin"]


async def test_wrong_password_is_generic_and_audited(
    client: AsyncClient, application: object
) -> None:
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": "wrong"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "The email or password is incorrect"

    async with application.state.database.session_factory() as session:  # type: ignore[attr-defined]
        count = await session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.action == "auth.login_failed")
        )
    assert count == 1


async def test_refresh_rotates_cookie(client: AsyncClient) -> None:
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    original = client.cookies.get("wc_refresh")
    csrf = client.cookies.get("wc_csrf")
    refreshed = await client.post(
        "/api/v1/auth/refresh",
        headers={"X-CSRF-Token": csrf or ""},
    )
    assert refreshed.status_code == 200, refreshed.text
    assert client.cookies.get("wc_refresh") != original
    assert client.cookies.get("wc_csrf") != csrf


async def test_refresh_replay_revokes_token_family(
    client: AsyncClient, application: object
) -> None:
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    original_refresh = client.cookies.get("wc_refresh")
    original_csrf = client.cookies.get("wc_csrf")
    assert original_refresh and original_csrf

    rotated = await client.post(
        "/api/v1/auth/refresh",
        headers={"X-CSRF-Token": original_csrf},
    )
    assert rotated.status_code == 200

    replay_transport = ASGITransport(app=application, raise_app_exceptions=False)
    async with AsyncClient(
        transport=replay_transport, base_url="http://testserver"
    ) as replay_client:
        replay = await replay_client.post(
            "/api/v1/auth/refresh",
            headers={
                "Cookie": f"wc_refresh={original_refresh}; wc_csrf=replay-token",
                "X-CSRF-Token": "replay-token",
            },
        )
    assert replay.status_code == 401

    family_revoked = await client.post(
        "/api/v1/auth/refresh",
        headers={"X-CSRF-Token": client.cookies.get("wc_csrf") or ""},
    )
    assert family_revoked.status_code == 401
