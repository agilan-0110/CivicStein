"""/api/v1/users (self-service) and /api/v1/admin (administrators)."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.auth.dependencies import CurrentUser, require_route_group
from app.modules.departments.schemas import DepartmentRead
from app.modules.departments.service import list_departments
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import (
    AdminUserCreate,
    AdminUserCreated,
    AdminUserUpdate,
    ProfileUpdate,
    UserList,
    UserRead,
)
from app.modules.users.service import AdminUserService, update_profile

users_router = APIRouter(prefix="/api/v1/users", tags=["users"])
admin_router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

admin_only = require_route_group("admin_users")


@users_router.patch("/me", response_model=UserRead)
async def update_me(
    payload: ProfileUpdate,
    current: CurrentUser = Depends(require_route_group("users_me")),
    db: AsyncSession = Depends(get_db),
) -> UserRead:
    return UserRead.from_user(await update_profile(db, current.user, payload))


# Static routes are registered before the dynamic /users/{user_id} routes.
@admin_router.get("/departments", response_model=list[DepartmentRead])
async def departments(
    current: CurrentUser = Depends(require_route_group("departments_read")),
    db: AsyncSession = Depends(get_db),
) -> list[DepartmentRead]:
    return await list_departments(db, include_counts=current.user.role == "admin")


@admin_router.get("/users", response_model=UserList)
async def list_users(
    role: Literal["citizen", "official", "supervisor", "admin"] | None = None,
    department_id: uuid.UUID | None = None,
    is_active: bool | None = None,
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current: CurrentUser = Depends(admin_only),
    db: AsyncSession = Depends(get_db),
) -> UserList:
    users, total = await UserRepository(db).search(
        role=role, department_id=department_id, is_active=is_active, query=q, page=page, page_size=page_size
    )
    return UserList(items=[UserRead.from_user(u) for u in users], total=total, page=page, page_size=page_size)


@admin_router.post("/users", response_model=AdminUserCreated, status_code=201)
async def create_user(
    payload: AdminUserCreate, current: CurrentUser = Depends(admin_only), db: AsyncSession = Depends(get_db)
) -> AdminUserCreated:
    user, link, expires = await AdminUserService(db, current.user).create(payload)
    return AdminUserCreated(user=UserRead.from_user(user), activation_link=link, activation_expires_at=expires)


@admin_router.get("/users/{user_id}", response_model=UserRead)
async def get_user(
    user_id: uuid.UUID, current: CurrentUser = Depends(admin_only), db: AsyncSession = Depends(get_db)
) -> UserRead:
    return UserRead.from_user(await AdminUserService(db, current.user).get(user_id))


@admin_router.patch("/users/{user_id}", response_model=UserRead)
async def update_user(
    user_id: uuid.UUID,
    payload: AdminUserUpdate,
    current: CurrentUser = Depends(admin_only),
    db: AsyncSession = Depends(get_db),
) -> UserRead:
    return UserRead.from_user(await AdminUserService(db, current.user).update(user_id, payload))


@admin_router.post("/users/{user_id}/deactivate", response_model=UserRead)
async def deactivate_user(
    user_id: uuid.UUID, current: CurrentUser = Depends(admin_only), db: AsyncSession = Depends(get_db)
) -> UserRead:
    return UserRead.from_user(await AdminUserService(db, current.user).deactivate(user_id))


@admin_router.post("/users/{user_id}/reactivate", response_model=UserRead)
async def reactivate_user(
    user_id: uuid.UUID, current: CurrentUser = Depends(admin_only), db: AsyncSession = Depends(get_db)
) -> UserRead:
    return UserRead.from_user(await AdminUserService(db, current.user).reactivate(user_id))


@admin_router.post("/users/{user_id}/reissue-activation", response_model=AdminUserCreated)
async def reissue_activation(
    user_id: uuid.UUID, current: CurrentUser = Depends(admin_only), db: AsyncSession = Depends(get_db)
) -> AdminUserCreated:
    user, link, expires = await AdminUserService(db, current.user).reissue_activation(user_id)
    return AdminUserCreated(user=UserRead.from_user(user), activation_link=link, activation_expires_at=expires)
