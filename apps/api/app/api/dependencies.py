from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any, cast

from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from app.core.config import Settings
from app.core.errors import AppError, AuthenticationError, AuthorizationError
from app.core.security import PasswordService, decode_access_token
from app.database.session import get_session
from app.models.auth import ROLE_ADMIN, User
from app.repositories.users import UserRepository


def get_app_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def get_password_service(request: Request) -> PasswordService:
    return cast(PasswordService, request.app.state.password_service)


async def get_current_user(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> User:
    settings: Settings = request.app.state.settings
    authorization = request.headers.get("Authorization")
    token: str | None = None
    auth_source = "cookie"
    if authorization:
        scheme, separator, credentials = authorization.partition(" ")
        if not separator or scheme.casefold() != "bearer" or not credentials:
            raise AuthenticationError("The Authorization header is invalid")
        token = credentials.strip()
        auth_source = "bearer"
    else:
        token = request.cookies.get(settings.access_cookie_name)
    if not token:
        raise AuthenticationError()

    claims = decode_access_token(token, settings)
    user = await UserRepository(session).get_by_id(claims.user_id)
    if user is None or not user.is_active or user.auth_version != claims.auth_version:
        raise AuthenticationError("The access token is no longer valid")
    request.state.auth_source = auth_source
    request.state.current_user_id = str(user.id)
    return user


RoleDependency = Callable[..., Coroutine[Any, Any, User]]


def require_roles(*allowed_roles: str) -> RoleDependency:
    allowed = set(allowed_roles)

    async def dependency(user: User = Depends(get_current_user)) -> User:
        roles = user.role_codes
        if ROLE_ADMIN not in roles and roles.isdisjoint(allowed):
            raise AuthorizationError()
        return user

    return dependency


def require_idempotency_key(
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=200),
) -> str:
    """Require a bounded caller key for expensive command deduplication."""

    normalized = idempotency_key.strip()
    if len(normalized) < 8:
        raise AppError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="invalid_idempotency_key",
            title="Invalid idempotency key",
            detail="Idempotency-Key must contain at least eight visible characters",
        )
    return normalized
