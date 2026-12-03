"""User API schemas. Responses never include password hashes."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.modules.departments.models import DEPARTMENT_NAMES

_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")

Role = Literal["citizen", "official", "supervisor", "admin"]
PrivilegedRole = Literal["official", "supervisor", "admin"]
Language = Literal["en", "ta"]


def normalize_email(value: str) -> str:
    return value.strip().lower()


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class EmailField(StrictModel):
    email: str = Field(max_length=320)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        value = normalize_email(value)
        if not _EMAIL_RE.match(value):
            raise ValueError("Enter a valid email address.")
        return value


class UserRead(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    role: Role
    department_id: uuid.UUID | None
    department_name: str | None
    preferred_language: Language
    is_active: bool
    activation_pending: bool
    created_at: datetime

    @classmethod
    def from_user(cls, user) -> "UserRead":
        return cls(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            role=user.role,
            department_id=user.department_id,
            department_name=DEPARTMENT_NAMES.get(user.department_id) if user.department_id else None,
            preferred_language=user.preferred_language,
            is_active=user.is_active,
            activation_pending=user.password_hash is None,
            created_at=user.created_at,
        )


class ProfileUpdate(StrictModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    preferred_language: Language | None = None


class AdminUserCreate(EmailField):
    display_name: str = Field(min_length=1, max_length=100)
    role: PrivilegedRole
    department_id: uuid.UUID | None = None


class AdminUserUpdate(StrictModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    role: PrivilegedRole | None = None
    department_id: uuid.UUID | None = None


class AdminUserCreated(BaseModel):
    user: UserRead
    # Shown once to the administrator; only its digest is stored.
    activation_link: str
    activation_expires_at: datetime


class UserList(BaseModel):
    items: list[UserRead]
    total: int
    page: int
    page_size: int


class PasswordField(StrictModel):
    password: SecretStr = Field(min_length=1, max_length=1024)
