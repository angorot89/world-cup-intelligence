from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AuthenticationError
from app.core.security import (
    PasswordService,
    create_access_token,
    ensure_aware,
    generate_csrf_token,
    generate_refresh_token,
    hash_refresh_token,
    normalize_email,
    utc_now,
)
from app.models.auth import RefreshSession, User
from app.repositories.refresh_sessions import RefreshSessionRepository
from app.repositories.users import UserRepository
from app.services.audit import AuditService


@dataclass(frozen=True, slots=True)
class AuthenticationResult:
    user: User
    access_token: str
    refresh_token: str | None
    csrf_token: str | None


class AuthService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        password_service: PasswordService,
    ) -> None:
        self.session = session
        self.settings = settings
        self.password_service = password_service
        self.users = UserRepository(session)
        self.refresh_sessions = RefreshSessionRepository(session)
        self.audit = AuditService(session)

    async def authenticate(
        self,
        *,
        email: str,
        password: str,
        create_refresh_session: bool,
        user_agent: str | None,
        request_id: str | None,
    ) -> AuthenticationResult:
        normalized_email = normalize_email(email)
        user = await self.users.get_by_normalized_email(normalized_email)
        valid_password = False
        if user is None:
            self.password_service.verify_dummy(password)
        else:
            valid_password = self.password_service.verify(password, user.password_hash)

        if user is None or not valid_password or not user.is_active:
            await self.audit.record(
                "auth.login_failed",
                actor_user_id=user.id if user is not None else None,
                request_id=request_id,
                details={"reason": "invalid_credentials"},
            )
            await self.session.commit()
            raise AuthenticationError("The email or password is incorrect")

        now = utc_now()
        user.last_login_at = now
        access_token = create_access_token(user, self.settings, now=now)
        raw_refresh: str | None = None
        csrf_token: str | None = None
        if create_refresh_session:
            material = generate_refresh_token(self.settings, now=now)
            refresh_session = RefreshSession(
                user_id=user.id,
                family_id=material.family_id,
                token_hash=material.token_hash,
                created_at=now,
                expires_at=material.expires_at,
                user_agent=(user_agent or "")[:512] or None,
            )
            await self.refresh_sessions.add(refresh_session)
            raw_refresh = material.raw_token
            csrf_token = generate_csrf_token()

        await self.audit.record(
            "auth.login_succeeded",
            actor_user_id=user.id,
            resource_type="user",
            resource_id=str(user.id),
            request_id=request_id,
            details={"delivery": "cookie" if create_refresh_session else "bearer"},
        )
        await self.session.commit()
        return AuthenticationResult(
            user=user,
            access_token=access_token,
            refresh_token=raw_refresh,
            csrf_token=csrf_token,
        )

    async def rotate_refresh_token(
        self,
        raw_refresh_token: str,
        *,
        user_agent: str | None,
        request_id: str | None,
    ) -> AuthenticationResult:
        now = utc_now()
        existing = await self.refresh_sessions.get_by_hash_for_update(
            hash_refresh_token(raw_refresh_token)
        )
        if existing is None:
            raise AuthenticationError("The refresh session is invalid")

        if existing.revoked_at is not None:
            await self.refresh_sessions.revoke_family(existing.family_id, now)
            await self.audit.record(
                "auth.refresh_reuse_detected",
                actor_user_id=existing.user_id,
                resource_type="refresh_session",
                resource_id=str(existing.id),
                request_id=request_id,
            )
            await self.session.commit()
            raise AuthenticationError("The refresh session is invalid")

        if ensure_aware(existing.expires_at) <= now or not existing.user.is_active:
            existing.revoked_at = now
            await self.audit.record(
                "auth.refresh_rejected",
                actor_user_id=existing.user_id,
                resource_type="refresh_session",
                resource_id=str(existing.id),
                request_id=request_id,
            )
            await self.session.commit()
            raise AuthenticationError("The refresh session is invalid or expired")

        material = generate_refresh_token(
            self.settings,
            family_id=existing.family_id,
            now=now,
        )
        replacement = RefreshSession(
            user_id=existing.user_id,
            family_id=material.family_id,
            token_hash=material.token_hash,
            created_at=now,
            expires_at=material.expires_at,
            user_agent=(user_agent or "")[:512] or None,
        )
        await self.refresh_sessions.add(replacement)
        existing.revoked_at = now
        existing.replaced_by_id = replacement.id
        await self.audit.record(
            "auth.refresh_rotated",
            actor_user_id=existing.user_id,
            resource_type="refresh_session",
            resource_id=str(replacement.id),
            request_id=request_id,
        )
        access_token = create_access_token(existing.user, self.settings, now=now)
        await self.session.commit()
        return AuthenticationResult(
            user=existing.user,
            access_token=access_token,
            refresh_token=material.raw_token,
            csrf_token=generate_csrf_token(),
        )

    async def logout(
        self,
        *,
        user: User,
        raw_refresh_token: str | None,
        request_id: str | None,
    ) -> None:
        now = utc_now()
        if raw_refresh_token:
            existing = await self.refresh_sessions.get_by_hash_for_update(
                hash_refresh_token(raw_refresh_token)
            )
            if existing is not None and existing.user_id == user.id and existing.revoked_at is None:
                existing.revoked_at = now
        await self.audit.record(
            "auth.logout",
            actor_user_id=user.id,
            resource_type="user",
            resource_id=str(user.id),
            request_id=request_id,
        )
        await self.session.commit()
