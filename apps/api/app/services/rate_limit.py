from __future__ import annotations

import hashlib

from redis.asyncio import Redis
from redis.exceptions import RedisError
from starlette import status

from app.core.config import Settings
from app.core.errors import AppError


class LoginRateLimiter:
    def __init__(self, redis: Redis, settings: Settings) -> None:
        self.redis = redis
        self.settings = settings

    async def enforce(self, *, client_ip: str, normalized_email: str) -> None:
        identity = hashlib.sha256(f"{client_ip}:{normalized_email}".encode()).hexdigest()
        key = f"rate:auth:login:{identity}"
        try:
            attempts = int(await self.redis.incr(key))
            if attempts == 1:
                await self.redis.expire(key, self.settings.login_rate_limit_window_seconds)
        except (RedisError, OSError, TimeoutError) as exc:
            raise AppError(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="authentication_temporarily_unavailable",
                title="Authentication temporarily unavailable",
                detail="Authentication cannot be completed safely right now",
            ) from exc
        if attempts > self.settings.login_rate_limit_attempts:
            raise AppError(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                code="login_rate_limited",
                title="Too many login attempts",
                detail="Wait before trying to sign in again",
                headers={"Retry-After": str(self.settings.login_rate_limit_window_seconds)},
                metadata={"retryAfterSeconds": self.settings.login_rate_limit_window_seconds},
            )
