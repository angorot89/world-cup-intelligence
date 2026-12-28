from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from jwt.exceptions import InvalidTokenError
from pwdlib import PasswordHash

from app.core.config import Settings
from app.core.errors import AuthenticationError
from app.models.auth import User


def utc_now() -> datetime:
    return datetime.now(UTC)


def ensure_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def normalize_email(email: str) -> str:
    return email.strip().casefold()


class PasswordService:
    def __init__(self) -> None:
        self._password_hash = PasswordHash.recommended()
        self._dummy_hash = self._password_hash.hash(
            "constant-dummy-password-used-only-to-balance-authentication-work"
        )

    def hash(self, password: str) -> str:
        return self._password_hash.hash(password)

    def verify(self, password: str, password_hash: str) -> bool:
        try:
            return self._password_hash.verify(password, password_hash)
        except (ValueError, TypeError):
            return False

    def verify_dummy(self, password: str) -> None:
        self.verify(password, self._dummy_hash)


@dataclass(frozen=True, slots=True)
class AccessTokenClaims:
    user_id: uuid.UUID
    auth_version: int
    token_id: uuid.UUID
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class RefreshTokenMaterial:
    raw_token: str
    token_hash: str
    family_id: uuid.UUID
    expires_at: datetime


def create_access_token(user: User, settings: Settings, *, now: datetime | None = None) -> str:
    issued_at = now or utc_now()
    expires_at = issued_at + timedelta(seconds=settings.access_token_ttl_seconds)
    payload: dict[str, Any] = {
        "sub": str(user.id),
        "ver": user.auth_version,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": issued_at,
        "nbf": issued_at,
        "exp": expires_at,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
    }
    return jwt.encode(
        payload,
        settings.jwt_secret.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )


def decode_access_token(token: str, settings: Settings) -> AccessTokenClaims:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["sub", "ver", "type", "jti", "iat", "nbf", "exp"]},
        )
        if payload["type"] != "access":
            raise AuthenticationError("The access token is invalid")
        return AccessTokenClaims(
            user_id=uuid.UUID(str(payload["sub"])),
            auth_version=int(payload["ver"]),
            token_id=uuid.UUID(str(payload["jti"])),
            expires_at=datetime.fromtimestamp(float(payload["exp"]), UTC),
        )
    except AuthenticationError:
        raise
    except (InvalidTokenError, KeyError, TypeError, ValueError) as exc:
        raise AuthenticationError("The access token is invalid or expired") from exc


def generate_refresh_token(
    settings: Settings,
    *,
    family_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> RefreshTokenMaterial:
    raw_token = secrets.token_urlsafe(48)
    issued_at = now or utc_now()
    return RefreshTokenMaterial(
        raw_token=raw_token,
        token_hash=hash_refresh_token(raw_token),
        family_id=family_id or uuid.uuid4(),
        expires_at=issued_at + timedelta(seconds=settings.refresh_token_ttl_seconds),
    )


def hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def csrf_tokens_match(cookie_token: str, header_token: str) -> bool:
    return secrets.compare_digest(cookie_token.encode(), header_token.encode())
