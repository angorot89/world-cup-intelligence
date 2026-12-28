from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Self

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class RawObjectStoreKind(StrEnum):
    LOCAL = "local"
    S3 = "s3"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="WORLD_CUP_",
        case_sensitive=False,
        populate_by_name=True,
        extra="ignore",
    )

    app_name: str = "World Cup Intelligence API"
    app_version: str = Field(
        default="0.1.0",
        validation_alias=AliasChoices("APP_VERSION", "WORLD_CUP_APP_VERSION"),
    )
    environment: Environment = Field(
        default=Environment.LOCAL,
        validation_alias=AliasChoices("APP_ENV", "ENVIRONMENT", "WORLD_CUP_ENVIRONMENT"),
    )
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    build_sha: str = "development"

    database_url: str = Field(
        default="postgresql+asyncpg://worldcup:worldcup@localhost:5432/worldcup",
        validation_alias=AliasChoices("DATABASE_URL", "WORLD_CUP_DATABASE_URL"),
    )
    database_pool_size: int = Field(default=10, ge=1, le=100)
    database_max_overflow: int = Field(default=20, ge=0, le=200)
    redis_url: str = Field(
        default="redis://localhost:6379/0",
        validation_alias=AliasChoices("REDIS_URL", "WORLD_CUP_REDIS_URL"),
    )
    dependency_timeout_seconds: float = Field(default=1.5, gt=0, le=10)
    readiness_check_migrations: bool = True

    jwt_secret: SecretStr = Field(
        default=SecretStr("local-development-only-change-this-secret-before-deployment"),
        validation_alias=AliasChoices("JWT_SECRET", "WORLD_CUP_JWT_SECRET"),
    )
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = Field(
        default="world-cup-intelligence-api",
        validation_alias=AliasChoices("JWT_ISSUER", "WORLD_CUP_JWT_ISSUER"),
    )
    jwt_audience: str = Field(
        default="world-cup-intelligence",
        validation_alias=AliasChoices("JWT_AUDIENCE", "WORLD_CUP_JWT_AUDIENCE"),
    )
    access_token_ttl_seconds: int = Field(default=900, ge=60, le=3600)
    refresh_token_ttl_seconds: int = Field(default=2_592_000, ge=3600, le=7_776_000)
    access_token_ttl_minutes: int | None = Field(
        default=None,
        ge=1,
        le=60,
        validation_alias=AliasChoices(
            "ACCESS_TOKEN_TTL_MINUTES", "WORLD_CUP_ACCESS_TOKEN_TTL_MINUTES"
        ),
    )
    refresh_token_ttl_days: int | None = Field(
        default=None,
        ge=1,
        le=90,
        validation_alias=AliasChoices("REFRESH_TOKEN_TTL_DAYS", "WORLD_CUP_REFRESH_TOKEN_TTL_DAYS"),
    )

    access_cookie_name: str = "wc_access"
    refresh_cookie_name: str = "wc_refresh"
    csrf_cookie_name: str = "wc_csrf"
    cookie_domain: str | None = Field(
        default=None,
        validation_alias=AliasChoices("COOKIE_DOMAIN", "WORLD_CUP_COOKIE_DOMAIN"),
    )
    cookie_secure: bool = Field(
        default=False,
        validation_alias=AliasChoices("COOKIE_SECURE", "WORLD_CUP_COOKIE_SECURE"),
    )
    cookie_samesite: str = "lax"

    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"],
        validation_alias=AliasChoices("CORS_ORIGINS", "WORLD_CUP_CORS_ORIGINS"),
    )
    trusted_hosts: list[str] = Field(
        default_factory=lambda: ["localhost", "127.0.0.1", "testserver"],
        validation_alias=AliasChoices("TRUSTED_HOSTS", "WORLD_CUP_TRUSTED_HOSTS"),
    )
    docs_enabled: bool = True

    login_rate_limit_attempts: int = Field(default=8, ge=1, le=100)
    login_rate_limit_window_seconds: int = Field(default=300, ge=10, le=3600)

    celery_broker_url: str = Field(
        default="redis://localhost:6379/1",
        validation_alias=AliasChoices("CELERY_BROKER_URL", "WORLD_CUP_CELERY_BROKER_URL"),
    )
    celery_result_backend: str = Field(
        default="redis://localhost:6379/2",
        validation_alias=AliasChoices("CELERY_RESULT_BACKEND", "WORLD_CUP_CELERY_RESULT_BACKEND"),
    )
    celery_task_time_limit_seconds: int = Field(default=3600, ge=10)

    provider_user_agent: str = Field(
        default="WorldCupIntelligence/0.1 (+operator-contact-required)",
        validation_alias=AliasChoices("PROVIDER_USER_AGENT", "WORLD_CUP_PROVIDER_USER_AGENT"),
    )
    fifa_provider_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("FIFA_PROVIDER_ENABLED", "WORLD_CUP_FIFA_PROVIDER_ENABLED"),
    )
    fifa_api_base_url: str = Field(
        default="https://api.fifa.com",
        validation_alias=AliasChoices("FIFA_API_BASE_URL", "WORLD_CUP_FIFA_API_BASE_URL"),
    )
    fifa_competition_id: str = Field(
        default="17",
        validation_alias=AliasChoices("FIFA_COMPETITION_ID", "WORLD_CUP_FIFA_COMPETITION_ID"),
    )
    fifa_season_id: str = Field(
        default="285023",
        validation_alias=AliasChoices("FIFA_SEASON_ID", "WORLD_CUP_FIFA_SEASON_ID"),
    )
    historical_results_provider_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "HISTORICAL_RESULTS_PROVIDER_ENABLED",
            "WORLD_CUP_HISTORICAL_RESULTS_PROVIDER_ENABLED",
        ),
    )
    historical_results_url: str = Field(
        default=(
            "https://raw.githubusercontent.com/martj42/international_results/master/results.csv"
        ),
        validation_alias=AliasChoices("HISTORICAL_RESULTS_URL", "WORLD_CUP_HISTORICAL_RESULTS_URL"),
    )

    raw_object_store: RawObjectStoreKind = Field(
        default=RawObjectStoreKind.LOCAL,
        validation_alias=AliasChoices("RAW_OBJECT_STORE", "WORLD_CUP_RAW_OBJECT_STORE"),
    )
    raw_object_local_path: str = Field(
        default="./data/raw",
        validation_alias=AliasChoices("RAW_OBJECT_LOCAL_PATH", "WORLD_CUP_RAW_OBJECT_LOCAL_PATH"),
    )
    s3_endpoint: str | None = Field(
        default=None,
        validation_alias=AliasChoices("S3_ENDPOINT", "WORLD_CUP_S3_ENDPOINT"),
    )
    s3_access_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("S3_ACCESS_KEY", "WORLD_CUP_S3_ACCESS_KEY"),
    )
    s3_secret_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("S3_SECRET_KEY", "WORLD_CUP_S3_SECRET_KEY"),
    )
    s3_bucket: str = Field(
        default="world-cup-raw",
        validation_alias=AliasChoices("S3_BUCKET", "WORLD_CUP_S3_BUCKET"),
    )
    s3_region: str = Field(
        default="us-east-1",
        validation_alias=AliasChoices("S3_REGION", "WORLD_CUP_S3_REGION"),
    )

    log_level: str = Field(
        default="INFO",
        validation_alias=AliasChoices("LOG_LEVEL", "WORLD_CUP_LOG_LEVEL"),
    )
    log_json: bool = True

    @field_validator("api_v1_prefix")
    @classmethod
    def validate_prefix(cls, value: str) -> str:
        if not value.startswith("/") or value.endswith("/"):
            raise ValueError("api_v1_prefix must start with '/' and not end with '/'")
        return value

    @field_validator("cookie_samesite")
    @classmethod
    def validate_samesite(cls, value: str) -> str:
        normalized = value.lower()
        if normalized not in {"lax", "strict", "none"}:
            raise ValueError("cookie_samesite must be lax, strict, or none")
        return normalized

    @field_validator("cookie_domain", mode="before")
    @classmethod
    def normalize_empty_cookie_domain(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("s3_endpoint", mode="before")
    @classmethod
    def normalize_empty_s3_endpoint(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("provider_user_agent")
    @classmethod
    def validate_provider_user_agent(cls, value: str) -> str:
        if len(value.strip()) < 12:
            raise ValueError("provider_user_agent must identify the application")
        return value

    @field_validator("fifa_api_base_url", "historical_results_url")
    @classmethod
    def validate_provider_url(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("provider URLs must use HTTPS")
        return value

    @field_validator("jwt_algorithm")
    @classmethod
    def validate_algorithm(cls, value: str) -> str:
        if value != "HS256":
            raise ValueError("only the explicitly configured HS256 algorithm is supported")
        return value

    @model_validator(mode="after")
    def validate_environment_security(self) -> Self:
        if self.access_token_ttl_minutes is not None:
            self.access_token_ttl_seconds = self.access_token_ttl_minutes * 60
        if self.refresh_token_ttl_days is not None:
            self.refresh_token_ttl_seconds = self.refresh_token_ttl_days * 86_400
        if not self.database_url.startswith(("postgresql+asyncpg://", "sqlite+aiosqlite://")):
            raise ValueError("database_url must use asyncpg or aiosqlite")
        if self.environment in {Environment.STAGING, Environment.PRODUCTION}:
            if self.debug:
                raise ValueError("debug must be disabled outside local/test")
            if not self.cookie_secure:
                raise ValueError("secure cookies are mandatory outside local/test")
            if not self.database_url.startswith("postgresql+asyncpg://"):
                raise ValueError("PostgreSQL is mandatory outside local/test")
            secret = self.jwt_secret.get_secret_value()
            if len(secret) < 32 or "local-development" in secret:
                raise ValueError("a strong deployment JWT secret is required")
            if "*" in self.cors_origins:
                raise ValueError("wildcard credentialed CORS is not allowed")
            if self.raw_object_store is not RawObjectStoreKind.S3:
                raise ValueError(
                    "S3-compatible immutable raw storage is mandatory outside local/test"
                )
            if self.s3_access_key is None or self.s3_secret_key is None:
                raise ValueError("S3 credentials are required outside local/test")
        if self.cookie_samesite == "none" and not self.cookie_secure:
            raise ValueError("SameSite=None cookies must be secure")
        return self

    @property
    def is_deployed(self) -> bool:
        return self.environment in {Environment.STAGING, Environment.PRODUCTION}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
