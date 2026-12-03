from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.departments.models import Department


class DepartmentRepository:
    """Read-only: the five domains are fixed for the MVP."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_all(self) -> list[Department]:
        return list(await self.db.scalars(select(Department).order_by(Department.name)))

    async def exists(self, department_id) -> bool:
        return await self.db.get(Department, department_id) is not None
