import pytest
from pydantic import ValidationError

from app.core.config import Environment, RawObjectStoreKind, Settings


def test_production_rejects_local_secret_and_insecure_cookie() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            environment=Environment.PRODUCTION,
            database_url="postgresql+asyncpg://user:pass@db/app",
            cookie_secure=False,
        )


def test_production_accepts_explicit_secure_configuration() -> None:
    settings = Settings(
        _env_file=None,
        environment=Environment.PRODUCTION,
        database_url="postgresql+asyncpg://user:pass@db/app",
        jwt_secret="a-strong-random-looking-secret-with-more-than-32-characters",
        cookie_secure=True,
        cors_origins=["https://app.example.test"],
        raw_object_store=RawObjectStoreKind.S3,
        s3_access_key="production-access-key",
        s3_secret_key="production-secret-key",
    )
    assert settings.is_deployed is True


def test_samesite_none_requires_secure_cookie() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, cookie_samesite="none", cookie_secure=False)


def test_compose_environment_variable_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite://")
    monkeypatch.setenv("ACCESS_TOKEN_TTL_MINUTES", "20")
    monkeypatch.setenv("REFRESH_TOKEN_TTL_DAYS", "14")
    settings = Settings(_env_file=None)
    assert settings.environment == Environment.TEST
    assert settings.database_url == "sqlite+aiosqlite://"
    assert settings.access_token_ttl_seconds == 1_200
    assert settings.refresh_token_ttl_seconds == 1_209_600
