from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alembic.config import Config
from alembic.script import ScriptDirectory
from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import Settings
from app.database.session import DatabaseResources
from app.schemas.health import DependencyCheck, ReadinessResponse

CheckFunction = Callable[[], Awaitable[DependencyCheck]]


class HealthService:
    def __init__(
        self,
        settings: Settings,
        database: DatabaseResources,
        redis: Redis,
    ) -> None:
        self.settings = settings
        self.database = database
        self.redis = redis

    async def _timed_check(self, operation: Callable[[], Awaitable[Any]]) -> DependencyCheck:
        started = time.perf_counter()
        try:
            async with asyncio.timeout(self.settings.dependency_timeout_seconds):
                await operation()
        except Exception:
            return DependencyCheck(
                status="error",
                latency_ms=round((time.perf_counter() - started) * 1000, 3),
            )
        return DependencyCheck(
            status="ok",
            latency_ms=round((time.perf_counter() - started) * 1000, 3),
        )

    async def check_database(self) -> DependencyCheck:
        async def operation() -> None:
            async with self.database.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))

        return await self._timed_check(operation)

    async def check_redis(self) -> DependencyCheck:
        async def operation() -> None:
            result = await self.redis.ping()
            if result is not True:
                raise RuntimeError("unexpected Redis PING result")

        return await self._timed_check(operation)

    @staticmethod
    def expected_migration_head() -> str:
        api_root = Path(__file__).resolve().parents[2]
        config = Config(str(api_root / "alembic.ini"))
        config.set_main_option("script_location", str(api_root / "alembic"))
        head = ScriptDirectory.from_config(config).get_current_head()
        if head is None:
            raise RuntimeError("Alembic has no migration head")
        return head

    async def check_migrations(self) -> DependencyCheck:
        if not self.settings.readiness_check_migrations:
            return DependencyCheck(status="skipped", latency_ms=0)

        async def operation() -> None:
            expected = self.expected_migration_head()
            async with self.database.engine.connect() as connection:
                current = await connection.scalar(text("SELECT version_num FROM alembic_version"))
            if current != expected:
                raise RuntimeError("database schema is not at the migration head")

        return await self._timed_check(operation)

    async def readiness(self) -> tuple[bool, ReadinessResponse]:
        database, redis, migrations = await asyncio.gather(
            self.check_database(),
            self.check_redis(),
            self.check_migrations(),
        )
        checks = {"database": database, "redis": redis, "migrations": migrations}
        ready = all(check.status in {"ok", "skipped"} for check in checks.values())
        return ready, ReadinessResponse(
            status="ready" if ready else "not_ready",
            service=self.settings.app_name,
            version=self.settings.app_version,
            timestamp=datetime.now(UTC),
            checks=checks,
        )
