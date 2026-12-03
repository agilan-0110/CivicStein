"""User accounts. Guests have no row; they use complaint-bound credentials (Spec 03)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Enum, ForeignKey, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.timeutil import utcnow

ROLES = ("citizen", "official", "supervisor", "admin")
DEPARTMENT_ROLES = ("official", "supervisor")
LANGUAGES = ("en", "ta")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        # Officials and supervisors belong to exactly one department;
        # citizens and administrators never do.
        CheckConstraint(
            "(role IN ('official', 'supervisor')) = (department_id IS NOT NULL)",
            name="ck_users_role_department",
        ),
        Index("ix_users_role", "role"),
        Index("ix_users_department_id", "department_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    # Stored trimmed and lowercased, so the unique constraint is case-insensitive.
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    # NULL until a provisioned account is activated.
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    role: Mapped[str] = mapped_column(Enum(*ROLES, name="user_role"), nullable=False)
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("departments.id", ondelete="RESTRICT"), nullable=True
    )
    preferred_language: Mapped[str] = mapped_column(
        Enum(*LANGUAGES, name="user_language"), nullable=False, default="en"
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    password_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
