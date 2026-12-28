from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.config import Environment, Settings
from app.database.base import Base
from app.database.session import DatabaseResources
from app.main import create_app
from app.models.auth import ROLE_ADMIN, ROLE_ANALYST, ROLE_VIEWER, Role, User

ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "correct horse battery staple"
VIEWER_EMAIL = "viewer@example.com"
VIEWER_PASSWORD = "viewer password long enough"


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, int] = {}
        self.closed = False

    async def ping(self) -> bool:
        return True

    async def incr(self, key: str) -> int:
        self.values[key] = self.values.get(key, 0) + 1
        return self.values[key]

    async def expire(self, key: str, seconds: int) -> bool:
        del seconds
        return key in self.values

    async def aclose(self) -> None:
        self.closed = True


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        environment=Environment.TEST,
        database_url="sqlite+aiosqlite://",
        redis_url="redis://unused/0",
        readiness_check_migrations=False,
        cookie_secure=False,
        log_json=False,
        login_rate_limit_attempts=8,
    )


@pytest_asyncio.fixture
async def application(settings: Settings) -> AsyncIterator[Any]:
    engine = create_async_engine(
        settings.database_url,
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    resources = DatabaseResources(
        engine=engine,
        session_factory=async_sessionmaker(engine, expire_on_commit=False, autoflush=False),
    )
    fake_redis = FakeRedis()
    app = create_app(
        settings,
        database_factory=lambda _: resources,
        redis_factory=lambda _: fake_redis,
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    async with app.router.lifespan_context(app):
        async with resources.session_factory() as session:
            viewer = Role(code=ROLE_VIEWER, description="Read")
            analyst = Role(code=ROLE_ANALYST, description="Analyze")
            admin = Role(code=ROLE_ADMIN, description="Administer")
            session.add_all([viewer, analyst, admin])
            session.add_all(
                [
                    User(
                        email=ADMIN_EMAIL,
                        email_normalized=ADMIN_EMAIL,
                        password_hash=app.state.password_service.hash(ADMIN_PASSWORD),
                        is_active=True,
                        auth_version=1,
                        roles=[admin],
                    ),
                    User(
                        email=VIEWER_EMAIL,
                        email_normalized=VIEWER_EMAIL,
                        password_hash=app.state.password_service.hash(VIEWER_PASSWORD),
                        is_active=True,
                        auth_version=1,
                        roles=[viewer],
                    ),
                ]
            )
            await session.commit()
        yield app


@pytest_asyncio.fixture
async def client(application: Any) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=application, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as http_client:
        yield http_client


async def bearer_headers(client: AsyncClient, email: str, password: str) -> dict[str, str]:
    response = await client.post("/api/v1/auth/token", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['accessToken']}"}
