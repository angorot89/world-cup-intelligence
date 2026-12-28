from __future__ import annotations

import inspect
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Any, cast

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.router import build_api_router
from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.security import PasswordService
from app.database.session import DatabaseResources, create_database_resources
from app.middleware.csrf import CSRFMiddleware
from app.middleware.request_id import RequestIDMiddleware
from app.observability.metrics import BuildInfo, HTTPMetricsMiddleware, HTTPMetricsRegistry

DatabaseFactory = Callable[[Settings], DatabaseResources]
RedisFactory = Callable[[Settings], Any]


def default_redis_factory(settings: Settings) -> Redis:
    return cast(
        Redis,
        Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=settings.dependency_timeout_seconds,
            socket_timeout=settings.dependency_timeout_seconds,
        ),
    )


def create_app(
    settings: Settings | None = None,
    *,
    database_factory: DatabaseFactory = create_database_resources,
    redis_factory: RedisFactory = default_redis_factory,
) -> FastAPI:
    application_settings = settings or get_settings()
    configure_logging(application_settings)

    @asynccontextmanager
    async def lifespan(application: FastAPI):  # type: ignore[no-untyped-def]
        database = database_factory(application_settings)
        redis = redis_factory(application_settings)
        application.state.database = database
        application.state.redis = redis
        try:
            yield
        finally:
            close_result = redis.aclose()
            if inspect.isawaitable(close_result):
                await close_result
            await database.engine.dispose()

    app = FastAPI(
        title=application_settings.app_name,
        version=application_settings.app_version,
        debug=application_settings.debug,
        docs_url="/docs" if application_settings.docs_enabled else None,
        redoc_url="/redoc" if application_settings.docs_enabled else None,
        openapi_url="/openapi.json" if application_settings.docs_enabled else None,
        lifespan=lifespan,
    )
    app.state.settings = application_settings
    app.state.password_service = PasswordService()
    metrics = HTTPMetricsRegistry(
        BuildInfo(
            service=application_settings.app_name,
            version=application_settings.app_version,
            build_sha=application_settings.build_sha,
            environment=application_settings.environment.value,
        )
    )
    app.state.metrics = metrics

    @app.get("/metrics", include_in_schema=False)
    async def prometheus_metrics() -> Response:
        return Response(
            content=metrics.render(),
            headers={"Content-Type": "text/plain; version=0.0.4; charset=utf-8"},
        )

    if application_settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=application_settings.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "Idempotency-Key",
                "X-CSRF-Token",
                "X-Request-ID",
            ],
            expose_headers=["X-Request-ID"],
        )
    if application_settings.trusted_hosts:
        app.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=application_settings.trusted_hosts,
        )
    app.add_middleware(CSRFMiddleware, settings=application_settings)
    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(HTTPMetricsMiddleware, registry=metrics)

    register_error_handlers(app)
    app.include_router(build_api_router(application_settings))
    return app


app = create_app()
