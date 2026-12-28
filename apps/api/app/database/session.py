from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings

AsyncSessionFactory = async_sessionmaker[AsyncSession]


@dataclass(frozen=True, slots=True)
class DatabaseResources:
    engine: AsyncEngine
    session_factory: AsyncSessionFactory


def create_database_resources(settings: Settings) -> DatabaseResources:
    engine_options: dict[str, Any] = {
        "pool_pre_ping": True,
    }
    if settings.database_url.startswith("postgresql+asyncpg://"):
        engine_options.update(
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
        )
    engine = create_async_engine(settings.database_url, **engine_options)
    return DatabaseResources(
        engine=engine,
        session_factory=async_sessionmaker(
            bind=engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        ),
    )


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    session_factory: AsyncSessionFactory = request.app.state.database.session_factory
    async with session_factory() as session:
        try:
            yield session
        except BaseException:
            await session.rollback()
            raise
