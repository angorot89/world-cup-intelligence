from __future__ import annotations

from typing import Literal, cast

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_password_service
from app.core.config import Settings
from app.core.errors import AuthenticationError
from app.core.security import PasswordService, normalize_email
from app.database.session import get_session
from app.models.auth import User
from app.schemas.auth import (
    BearerTokenResponse,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
)
from app.schemas.users import UserEnvelope, UserRead
from app.services.auth import AuthenticationResult, AuthService
from app.services.rate_limit import LoginRateLimiter

router = APIRouter(prefix="/auth", tags=["authentication"])


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _same_site(settings: Settings) -> Literal["lax", "strict", "none"]:
    return cast(Literal["lax", "strict", "none"], settings.cookie_samesite)


def set_auth_cookies(
    response: Response,
    result: AuthenticationResult,
    settings: Settings,
) -> None:
    if result.refresh_token is None or result.csrf_token is None:
        raise RuntimeError("cookie authentication requires refresh and CSRF tokens")
    response.set_cookie(
        settings.access_cookie_name,
        result.access_token,
        max_age=settings.access_token_ttl_seconds,
        httponly=True,
        path="/",
        secure=settings.cookie_secure,
        samesite=_same_site(settings),
        domain=settings.cookie_domain,
    )
    response.set_cookie(
        settings.refresh_cookie_name,
        result.refresh_token,
        max_age=settings.refresh_token_ttl_seconds,
        httponly=True,
        path=f"{settings.api_v1_prefix}/auth",
        secure=settings.cookie_secure,
        samesite=_same_site(settings),
        domain=settings.cookie_domain,
    )
    response.set_cookie(
        settings.csrf_cookie_name,
        result.csrf_token,
        max_age=settings.refresh_token_ttl_seconds,
        httponly=False,
        path="/",
        secure=settings.cookie_secure,
        samesite=_same_site(settings),
        domain=settings.cookie_domain,
    )


def clear_auth_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        settings.access_cookie_name,
        path="/",
        domain=settings.cookie_domain,
        secure=settings.cookie_secure,
        httponly=True,
        samesite=_same_site(settings),
    )
    response.delete_cookie(
        settings.refresh_cookie_name,
        path=f"{settings.api_v1_prefix}/auth",
        domain=settings.cookie_domain,
        secure=settings.cookie_secure,
        httponly=True,
        samesite=_same_site(settings),
    )
    response.delete_cookie(
        settings.csrf_cookie_name,
        path="/",
        domain=settings.cookie_domain,
        secure=settings.cookie_secure,
        httponly=False,
        samesite=_same_site(settings),
    )


async def _enforce_rate_limit(request: Request, email: str) -> None:
    limiter = LoginRateLimiter(request.app.state.redis, request.app.state.settings)
    await limiter.enforce(client_ip=_client_ip(request), normalized_email=normalize_email(email))


@router.post("/login", response_model=LoginResponse)
async def login(
    data: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
    password_service: PasswordService = Depends(get_password_service),
) -> LoginResponse:
    await _enforce_rate_limit(request, str(data.email))
    service = AuthService(session, request.app.state.settings, password_service)
    result = await service.authenticate(
        email=str(data.email),
        password=data.password,
        create_refresh_session=True,
        user_agent=request.headers.get("User-Agent"),
        request_id=request.state.request_id,
    )
    set_auth_cookies(response, result, request.app.state.settings)
    return LoginResponse(user=UserRead.from_orm_user(result.user))


@router.post("/token", response_model=BearerTokenResponse)
async def bearer_token(
    data: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    password_service: PasswordService = Depends(get_password_service),
) -> BearerTokenResponse:
    await _enforce_rate_limit(request, str(data.email))
    settings: Settings = request.app.state.settings
    result = await AuthService(session, settings, password_service).authenticate(
        email=str(data.email),
        password=data.password,
        create_refresh_session=False,
        user_agent=request.headers.get("User-Agent"),
        request_id=request.state.request_id,
    )
    return BearerTokenResponse(
        access_token=result.access_token,
        expires_in=settings.access_token_ttl_seconds,
    )


@router.post("/refresh", response_model=LoginResponse)
async def refresh(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
    password_service: PasswordService = Depends(get_password_service),
) -> LoginResponse:
    settings: Settings = request.app.state.settings
    raw_refresh = request.cookies.get(settings.refresh_cookie_name)
    if not raw_refresh:
        raise AuthenticationError("A refresh session is required")
    result = await AuthService(session, settings, password_service).rotate_refresh_token(
        raw_refresh,
        user_agent=request.headers.get("User-Agent"),
        request_id=request.state.request_id,
    )
    set_auth_cookies(response, result, settings)
    return LoginResponse(user=UserRead.from_orm_user(result.user))


@router.post("/logout", response_model=LogoutResponse)
async def logout(
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    password_service: PasswordService = Depends(get_password_service),
) -> LogoutResponse:
    settings: Settings = request.app.state.settings
    await AuthService(session, settings, password_service).logout(
        user=user,
        raw_refresh_token=request.cookies.get(settings.refresh_cookie_name),
        request_id=request.state.request_id,
    )
    clear_auth_cookies(response, settings)
    return LogoutResponse()


@router.get("/me", response_model=UserEnvelope)
async def current_session(user: User = Depends(get_current_user)) -> UserEnvelope:
    return UserEnvelope(user=UserRead.from_orm_user(user))
