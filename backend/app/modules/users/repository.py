"""User persistence. Parameterized SQLAlchemy only."""

from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import User


class UserRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get(self, user_id: uuid.UUID) -> User | None:
        return await self.db.get(User, user_id)

    async def get_by_email(self, email: str) -> User | None:
        return await self.db.scalar(select(User).where(User.email == email))

    async def add(self, user: User) -> User:
        self.db.add(user)
        await self.db.flush()
        return user

    async def count_active_admins(self) -> int:
        return int(await self.db.scalar(
            select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True))
        ) or 0)

    async def search(
        self,
        *,
        role: str | None,
        department_id: uuid.UUID | None,
        is_active: bool | None,
        query: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[User], int]:
        conditions = []
        if role:
            conditions.append(User.role == role)
        if department_id:
            conditions.append(User.department_id == department_id)
        if is_active is not None:
            conditions.append(User.is_active.is_(is_active))
        if query:
            pattern = f"%{query.lower()}%"
            conditions.append(or_(User.email.like(pattern), func.lower(User.display_name).like(pattern)))
        total = int(await self.db.scalar(select(func.count()).select_from(User).where(*conditions)) or 0)
        rows = await self.db.scalars(
            select(User).where(*conditions).order_by(User.created_at.desc(), User.id)
            .offset((page - 1) * page_size).limit(page_size)
        )
        return list(rows), total

    async def counts_by_department(self) -> dict[uuid.UUID, int]:
        rows = await self.db.execute(
            select(User.department_id, func.count()).where(User.department_id.is_not(None))
            .group_by(User.department_id)
        )
        return {dep_id: int(count) for dep_id, count in rows.all()}
