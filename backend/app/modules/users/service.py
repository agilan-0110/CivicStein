"""Profile self-service and administrator account management.
Every privileged change writes an audit row in the same transaction."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppValidationError, ConflictError, NotFoundError
from app.modules.audit import service as audit
from app.modules.auth.repository import ActivationRepository, SessionRepository
from app.modules.auth.service import activation_link, issue_activation_token
from app.modules.departments.repository import DepartmentRepository
from app.modules.users.models import DEPARTMENT_ROLES, User
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import AdminUserCreate, AdminUserUpdate, ProfileUpdate


async def update_profile(db: AsyncSession, user: User, payload: ProfileUpdate) -> User:
    if payload.display_name is not None:
        user.display_name = payload.display_name
    if payload.preferred_language is not None:
        user.preferred_language = payload.preferred_language
    await db.commit()
    return user


class AdminUserService:
    def __init__(self, db: AsyncSession, actor: User) -> None:
        self.db = db
        self.actor = actor
        self.users = UserRepository(db)
        self.sessions = SessionRepository(db)
        self.activations = ActivationRepository(db)

    async def _validate_department(self, role: str, department_id: uuid.UUID | None) -> None:
        if role in DEPARTMENT_ROLES:
            if department_id is None:
                raise AppValidationError("Officials and supervisors must belong to a department.")
            if not await DepartmentRepository(self.db).exists(department_id):
                raise AppValidationError("The selected department does not exist.")
        elif department_id is not None:
            raise AppValidationError("Administrators do not belong to a department.")

    async def _get(self, user_id: uuid.UUID) -> User:
        user = await self.users.get(user_id)
        if user is None:
            raise NotFoundError()
        return user

    async def create(self, payload: AdminUserCreate) -> tuple[User, str, datetime]:
        await self._validate_department(payload.role, payload.department_id)
        if await self.users.get_by_email(payload.email) is not None:
            raise ConflictError("An account with this email already exists.")
        user = User(
            email=payload.email,
            password_hash=None,
            display_name=payload.display_name,
            role=payload.role,
            department_id=payload.department_id,
            is_active=False,
        )
        await self.users.add(user)
        token, raw = issue_activation_token(user.id, self.actor.id)
        await self.activations.add(token)
        await audit.record(
            self.db, action_code="user.provisioned", actor_user_id=self.actor.id, target_user_id=user.id,
            detail={"role": user.role, "department_id": str(user.department_id) if user.department_id else None},
        )
        await self.db.commit()
        return user, activation_link(raw), token.expires_at

    async def get(self, user_id: uuid.UUID) -> User:
        return await self._get(user_id)

    async def update(self, user_id: uuid.UUID, payload: AdminUserUpdate) -> User:
        user = await self._get(user_id)
        fields = payload.model_fields_set
        if user.role == "citizen" and ({"role", "department_id"} & fields):
            raise AppValidationError("Citizen accounts cannot be given staff roles.")
        new_role = payload.role if "role" in fields and payload.role else user.role
        new_department = payload.department_id if "department_id" in fields else user.department_id
        if new_role not in DEPARTMENT_ROLES and "department_id" not in fields:
            new_department = None
        changes: dict[str, object] = {}
        if (new_role, new_department) != (user.role, user.department_id):
            await self._validate_department(new_role, new_department)
            if user.id == self.actor.id and new_role != "admin":
                raise ConflictError("You cannot remove your own administrator role.")
            if user.role == "admin" and new_role != "admin" and user.is_active and await self.users.count_active_admins() <= 1:
                raise ConflictError("The last active administrator cannot be changed.")
            changes.update({
                "role": {"from": user.role, "to": new_role},
                "department_id": {
                    "from": str(user.department_id) if user.department_id else None,
                    "to": str(new_department) if new_department else None,
                },
            })
            user.role, user.department_id = new_role, new_department
            await self.sessions.revoke_all_for_user(user.id, "role_changed")
        if "display_name" in fields and payload.display_name:
            user.display_name = payload.display_name
            changes["display_name_changed"] = True
        if changes:
            await audit.record(
                self.db, action_code="user.updated", actor_user_id=self.actor.id, target_user_id=user.id,
                detail=changes,
            )
        await self.db.commit()
        return user

    async def deactivate(self, user_id: uuid.UUID) -> User:
        user = await self._get(user_id)
        if user.id == self.actor.id:
            raise ConflictError("You cannot deactivate your own account.")
        if user.role == "admin" and user.is_active and await self.users.count_active_admins() <= 1:
            raise ConflictError("The last active administrator cannot be deactivated.")
        user.is_active = False
        await self.sessions.revoke_all_for_user(user.id, "deactivated")
        await audit.record(self.db, action_code="user.deactivated", actor_user_id=self.actor.id, target_user_id=user.id)
        await self.db.commit()
        return user

    async def reactivate(self, user_id: uuid.UUID) -> User:
        user = await self._get(user_id)
        if user.password_hash is None:
            raise ConflictError("This account has not been activated. Reissue the activation link instead.")
        user.is_active = True
        await audit.record(self.db, action_code="user.reactivated", actor_user_id=self.actor.id, target_user_id=user.id)
        await self.db.commit()
        return user

    async def reissue_activation(self, user_id: uuid.UUID) -> tuple[User, str, datetime]:
        user = await self._get(user_id)
        if user.password_hash is not None:
            raise ConflictError("This account is already activated.")
        await self.activations.invalidate_for_user(user.id)
        token, raw = issue_activation_token(user.id, self.actor.id)
        await self.activations.add(token)
        await audit.record(
            self.db, action_code="user.activation_reissued", actor_user_id=self.actor.id, target_user_id=user.id
        )
        await self.db.commit()
        return user, activation_link(raw), token.expires_at
