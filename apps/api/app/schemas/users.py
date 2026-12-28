from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import EmailStr, Field, field_validator

from app.models.auth import KNOWN_ROLES, User
from app.schemas.common import APIModel


class UserRead(APIModel):
    id: uuid.UUID
    email: EmailStr
    display_name: str | None
    is_active: bool
    roles: list[str]
    created_at: datetime

    @classmethod
    def from_orm_user(cls, user: User) -> UserRead:
        return cls(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            is_active=user.is_active,
            roles=sorted(user.role_codes),
            created_at=user.created_at,
        )


class UserEnvelope(APIModel):
    user: UserRead


class AdminUserCreate(APIModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=1024)
    display_name: str | None = Field(default=None, max_length=120)
    roles: set[str] = Field(default_factory=lambda: {"viewer"})

    @field_validator("roles")
    @classmethod
    def validate_roles(cls, value: set[str]) -> set[str]:
        unknown = value - KNOWN_ROLES
        if unknown:
            raise ValueError(f"unknown roles: {', '.join(sorted(unknown))}")
        if not value:
            raise ValueError("at least one role is required")
        return value


class AdminUserUpdate(APIModel):
    display_name: str | None = Field(default=None, max_length=120)
    is_active: bool | None = None
    roles: set[str] | None = None

    @field_validator("roles")
    @classmethod
    def validate_roles(cls, value: set[str] | None) -> set[str] | None:
        if value is None:
            return value
        unknown = value - KNOWN_ROLES
        if unknown:
            raise ValueError(f"unknown roles: {', '.join(sorted(unknown))}")
        if not value:
            raise ValueError("at least one role is required")
        return value


class UserList(APIModel):
    items: list[UserRead]
    total: int
    limit: int
    offset: int
