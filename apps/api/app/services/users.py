from __future__ import annotations

import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from app.core.errors import AppError
from app.core.security import PasswordService, normalize_email, utc_now
from app.models.auth import ROLE_ADMIN, User
from app.repositories.refresh_sessions import RefreshSessionRepository
from app.repositories.users import UserRepository
from app.schemas.users import AdminUserCreate, AdminUserUpdate
from app.services.audit import AuditService


class UserService:
    def __init__(self, session: AsyncSession, password_service: PasswordService) -> None:
        self.session = session
        self.password_service = password_service
        self.users = UserRepository(session)
        self.refresh_sessions = RefreshSessionRepository(session)
        self.audit = AuditService(session)

    async def create_user(
        self,
        data: AdminUserCreate,
        *,
        actor_user_id: uuid.UUID | None,
        request_id: str | None,
    ) -> User:
        normalized = normalize_email(str(data.email))
        if await self.users.get_by_normalized_email(normalized) is not None:
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="email_already_registered",
                title="Email already registered",
                detail="A user with that email already exists",
            )
        roles = await self.users.get_roles(data.roles)
        if len(roles) != len(data.roles):
            raise AppError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="invalid_roles",
                title="Invalid roles",
                detail="One or more roles are not configured",
            )
        user = User(
            email=str(data.email).strip(),
            email_normalized=normalized,
            display_name=data.display_name,
            password_hash=self.password_service.hash(data.password),
            is_active=True,
            auth_version=1,
            roles=roles,
        )
        try:
            await self.users.add(user)
            await self.audit.record(
                "admin.user_created",
                actor_user_id=actor_user_id,
                resource_type="user",
                resource_id=str(user.id),
                request_id=request_id,
                details={"roles": sorted(data.roles)},
            )
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="email_already_registered",
                title="Email already registered",
                detail="A user with that email already exists",
            ) from exc
        return user

    async def update_user(
        self,
        user_id: uuid.UUID,
        data: AdminUserUpdate,
        *,
        actor: User,
        request_id: str | None,
    ) -> User:
        target = await self.users.get_by_id(user_id)
        if target is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="user_not_found",
                title="User not found",
                detail="The requested user does not exist",
            )

        if target.id == actor.id:
            removes_admin = data.roles is not None and ROLE_ADMIN not in data.roles
            disables_self = data.is_active is False
            if removes_admin or disables_self:
                raise AppError(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    code="cannot_remove_own_access",
                    title="Cannot remove own access",
                    detail=(
                        "Administrators cannot disable themselves or remove their own admin role"
                    ),
                )

        security_changed = False
        changes: dict[str, object] = {}
        if "display_name" in data.model_fields_set:
            target.display_name = data.display_name
            changes["displayNameChanged"] = True
        if data.is_active is not None and data.is_active != target.is_active:
            target.is_active = data.is_active
            security_changed = True
            changes["isActive"] = data.is_active
        if data.roles is not None and data.roles != target.role_codes:
            roles = await self.users.get_roles(data.roles)
            if len(roles) != len(data.roles):
                raise AppError(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    code="invalid_roles",
                    title="Invalid roles",
                    detail="One or more roles are not configured",
                )
            target.roles = roles
            security_changed = True
            changes["roles"] = sorted(data.roles)
        if security_changed:
            target.auth_version += 1
            await self.refresh_sessions.revoke_user_sessions(target.id, utc_now())

        await self.audit.record(
            "admin.user_updated",
            actor_user_id=actor.id,
            resource_type="user",
            resource_id=str(target.id),
            request_id=request_id,
            details=changes,
        )
        await self.session.commit()
        return target
