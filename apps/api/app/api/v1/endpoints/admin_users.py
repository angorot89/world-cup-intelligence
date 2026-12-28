from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_password_service, require_roles
from app.core.security import PasswordService
from app.database.session import get_session
from app.models.auth import ROLE_ADMIN, User
from app.repositories.users import UserRepository
from app.schemas.users import AdminUserCreate, AdminUserUpdate, UserList, UserRead
from app.services.users import UserService

router = APIRouter(prefix="/admin/users", tags=["administration"])
admin_user = require_roles(ROLE_ADMIN)


@router.get("", response_model=UserList)
async def list_users(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(admin_user),
    session: AsyncSession = Depends(get_session),
) -> UserList:
    users, total = await UserRepository(session).list(limit=limit, offset=offset)
    return UserList(
        items=[UserRead.from_orm_user(user) for user in users],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def create_user(
    data: AdminUserCreate,
    request: Request,
    actor: User = Depends(admin_user),
    session: AsyncSession = Depends(get_session),
    password_service: PasswordService = Depends(get_password_service),
) -> UserRead:
    user = await UserService(session, password_service).create_user(
        data,
        actor_user_id=actor.id,
        request_id=request.state.request_id,
    )
    return UserRead.from_orm_user(user)


@router.patch("/{user_id}", response_model=UserRead)
async def update_user(
    user_id: uuid.UUID,
    data: AdminUserUpdate,
    request: Request,
    actor: User = Depends(admin_user),
    session: AsyncSession = Depends(get_session),
    password_service: PasswordService = Depends(get_password_service),
) -> UserRead:
    user = await UserService(session, password_service).update_user(
        user_id,
        data,
        actor=actor,
        request_id=request.state.request_id,
    )
    return UserRead.from_orm_user(user)
