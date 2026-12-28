from __future__ import annotations

import os

import pytest
from redis.asyncio import Redis

REDIS_URL = os.environ.get("TEST_REDIS_URL") or (
    os.environ.get("REDIS_URL") if os.environ.get("APP_ENV") == "test" else None
)


@pytest.mark.integration
@pytest.mark.skipif(not REDIS_URL, reason="TEST_REDIS_URL is not configured")
async def test_redis_ping() -> None:
    redis = Redis.from_url(REDIS_URL or "", decode_responses=True)
    try:
        assert await redis.ping() is True
    finally:
        await redis.aclose()
