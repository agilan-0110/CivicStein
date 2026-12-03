"""Departments (seeded with the five fixed domains) and users.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Must match app.modules.departments.models.DEPARTMENT_SEED.
SEED = (
    ("6a1f0c3e-0001-4c5e-9a00-000000000001", "roads", "Roads"),
    ("6a1f0c3e-0002-4c5e-9a00-000000000002", "water_supply", "Water Supply"),
    ("6a1f0c3e-0003-4c5e-9a00-000000000003", "drainage", "Drainage"),
    ("6a1f0c3e-0004-4c5e-9a00-000000000004", "streetlights", "Streetlights"),
    ("6a1f0c3e-0005-4c5e-9a00-000000000005", "electricity", "Electricity"),
)

user_role = sa.Enum("citizen", "official", "supervisor", "admin", name="user_role")
user_language = sa.Enum("en", "ta", name="user_language")


def upgrade() -> None:
    op.create_table(
        "departments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("code", sa.String(32), nullable=False, unique=True),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    values = ", ".join(f"('{i}', '{c}', '{n}', now())" for i, c, n in SEED)
    # Constant values only; ON CONFLICT keeps the seed idempotent.
    op.execute(
        "INSERT INTO departments (id, code, name, created_at) VALUES "
        f"{values} ON CONFLICT (code) DO NOTHING"
    )

    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=True),
        sa.Column("display_name", sa.String(100), nullable=False),
        sa.Column("role", user_role, nullable=False),
        sa.Column(
            "department_id", sa.Uuid(),
            sa.ForeignKey("departments.id", ondelete="RESTRICT"), nullable=True,
        ),
        sa.Column("preferred_language", user_language, nullable=False, server_default="en"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("password_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "(role IN ('official', 'supervisor')) = (department_id IS NOT NULL)",
            name="ck_users_role_department",
        ),
    )
    op.create_index("ix_users_role", "users", ["role"])
    op.create_index("ix_users_department_id", "users", ["department_id"])


def downgrade() -> None:
    op.drop_index("ix_users_department_id", table_name="users")
    op.drop_index("ix_users_role", table_name="users")
    op.drop_table("users")
    op.drop_table("departments")
    user_language.drop(op.get_bind(), checkfirst=True)
    user_role.drop(op.get_bind(), checkfirst=True)
