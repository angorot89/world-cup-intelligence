from __future__ import annotations

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from app.core.config import Settings
from app.core.errors import problem_response
from app.core.security import csrf_tokens_match

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class CSRFMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: object, settings: Settings) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self.settings = settings
        prefix = settings.api_v1_prefix
        self.csrf_exempt_paths = {
            f"{prefix}/auth/login",
            f"{prefix}/auth/token",
        }

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method not in UNSAFE_METHODS:
            return await call_next(request)

        origin = request.headers.get("Origin")
        if origin and origin not in self.settings.cors_origins:
            return problem_response(
                request,
                status_code=403,
                code="origin_not_allowed",
                title="Forbidden origin",
                detail="The request origin is not allowed",
            )

        if request.url.path in self.csrf_exempt_paths:
            return await call_next(request)

        authorization = request.headers.get("Authorization")
        has_auth_cookie = bool(
            request.cookies.get(self.settings.access_cookie_name)
            or request.cookies.get(self.settings.refresh_cookie_name)
        )
        if has_auth_cookie and not authorization:
            cookie_token = request.cookies.get(self.settings.csrf_cookie_name, "")
            header_token = request.headers.get("X-CSRF-Token", "")
            if (
                not cookie_token
                or not header_token
                or not csrf_tokens_match(cookie_token, header_token)
            ):
                return problem_response(
                    request,
                    status_code=403,
                    code="csrf_validation_failed",
                    title="CSRF validation failed",
                    detail="A valid CSRF token is required",
                )
        return await call_next(request)
