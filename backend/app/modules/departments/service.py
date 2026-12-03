from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.departments.repository import DepartmentRepository
from app.modules.departments.schemas import DepartmentRead
from app.modules.users.repository import UserRepository


async def list_departments(db: AsyncSession, *, include_counts: bool) -> list[DepartmentRead]:
    departments = await DepartmentRepository(db).list_all()
    counts = await UserRepository(db).counts_by_department() if include_counts else {}
    return [
        DepartmentRead(
            id=d.id, code=d.code, name=d.name,
            user_count=counts.get(d.id, 0) if include_counts else None,
        )
        for d in departments
    ]
