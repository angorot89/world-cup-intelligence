from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.auth import Role, User


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        statement = select(User).where(User.id == user_id).options(selectinload(User.roles))
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def get_by_normalized_email(self, email_normalized: str) -> User | None:
        statement = (
            select(User)
            .where(User.email_normalized == email_normalized)
            .options(selectinload(User.roles))
        )
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def get_roles(self, codes: set[str]) -> list[Role]:
        if not codes:
            return []
        statement = select(Role).where(Role.code.in_(codes)).order_by(Role.code)
        return list((await self.session.scalars(statement)).all())

    async def add(self, user: User) -> User:
        self.session.add(user)
        await self.session.flush()
        return user

    async def list(self, *, limit: int, offset: int) -> tuple[list[User], int]:
        users_statement = (
            select(User)
            .options(selectinload(User.roles))
            .order_by(User.created_at, User.id)
            .limit(limit)
            .offset(offset)
        )
        count_statement = select(func.count()).select_from(User)
        users = list((await self.session.scalars(users_statement)).all())
        total = int((await self.session.scalar(count_statement)) or 0)
        return users, total
