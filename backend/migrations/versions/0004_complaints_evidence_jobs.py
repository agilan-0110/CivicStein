"""Complaints, evidence, status history, AI analyses and processing jobs.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-03
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _now(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, server_default=None if nullable else sa.text("now()"))


def _json(name: str, default: str) -> sa.Column:
    return sa.Column(name, postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text(f"'{default}'::jsonb"))


def upgrade() -> None:
    op.create_table(
        "complaints",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("reference", sa.String(20), nullable=False, unique=True),
        sa.Column("citizen_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("submission_type", sa.String(16), nullable=False),
        sa.Column("tracking_binding", sa.String(64), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("description_language", sa.String(8), nullable=False, server_default="auto"),
        sa.Column("status", sa.String(32), nullable=False, server_default="submitted"),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("gps_accuracy_m", sa.Float(), nullable=True),
        sa.Column("location_source", sa.String(16), nullable=False, server_default="device"),
        sa.Column("device_latitude", sa.Float(), nullable=True),
        sa.Column("device_longitude", sa.Float(), nullable=True),
        sa.Column("landmark", sa.String(200), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=True),
        _now("received_at"),
        sa.Column("safety_exception_reason", sa.String(300), nullable=True),
        sa.Column("ai_consent", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ai_status", sa.String(16), nullable=False, server_default="queued"),
        _json("preliminary_categories", "[]"),
        _json("verification_flags", "{}"),
        _now("created_at"),
        _now("updated_at"),
        sa.CheckConstraint("submission_type IN ('citizen', 'guest')", name="ck_complaints_submission_type"),
        sa.CheckConstraint(
            "(submission_type = 'guest') = (tracking_binding IS NOT NULL)", name="ck_complaints_guest_binding"
        ),
    )
    op.create_index("ix_complaints_citizen_created", "complaints", ["citizen_id", "created_at"])
    op.create_index("ix_complaints_status", "complaints", ["status"])

    op.create_table(
        "evidence",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("complaint_id", sa.Uuid(), sa.ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("storage_path", sa.String(300), nullable=False, unique=True),
        sa.Column("content_type", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("perceptual_hash", sa.String(16), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("duplicate_of_evidence_id", sa.Uuid(), sa.ForeignKey("evidence.id", ondelete="SET NULL"), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=True),
        _now("created_at"),
        sa.CheckConstraint("kind IN ('photo', 'audio')", name="ck_evidence_kind"),
    )
    op.create_index("ix_evidence_complaint_id", "evidence", ["complaint_id"])
    op.create_index("ix_evidence_sha256", "evidence", ["sha256"])
    op.create_index("ix_evidence_perceptual_hash", "evidence", ["perceptual_hash"])

    op.create_table(
        "complaint_status_history",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("complaint_id", sa.Uuid(), sa.ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_status", sa.String(32), nullable=True),
        sa.Column("to_status", sa.String(32), nullable=False),
        sa.Column("actor_type", sa.String(16), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("note", sa.String(300), nullable=True),
        _now("created_at"),
    )
    op.create_index("ix_complaint_status_history_complaint", "complaint_status_history", ["complaint_id", "created_at"])

    op.create_table(
        "ai_analyses",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("complaint_id", sa.Uuid(), sa.ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("provider", sa.String(32), nullable=True),
        sa.Column("model", sa.String(80), nullable=True),
        _json("result", "{}"),
        sa.Column("error_code", sa.String(48), nullable=True),
        _now("created_at"),
        sa.UniqueConstraint("complaint_id", "kind", "version", name="uq_ai_analyses_complaint_kind_version"),
    )

    op.create_table(
        "processing_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("complaint_id", sa.Uuid(), sa.ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        _now("run_after"),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(48), nullable=True),
        sa.Column("idempotency_key", sa.String(120), nullable=False, unique=True),
        _now("created_at"),
        _now("updated_at"),
    )
    op.create_index("ix_processing_jobs_status_run_after", "processing_jobs", ["status", "run_after"])


def downgrade() -> None:
    op.drop_index("ix_processing_jobs_status_run_after", table_name="processing_jobs")
    op.drop_table("processing_jobs")
    op.drop_table("ai_analyses")
    op.drop_index("ix_complaint_status_history_complaint", table_name="complaint_status_history")
    op.drop_table("complaint_status_history")
    op.drop_index("ix_evidence_perceptual_hash", table_name="evidence")
    op.drop_index("ix_evidence_sha256", table_name="evidence")
    op.drop_index("ix_evidence_complaint_id", table_name="evidence")
    op.drop_table("evidence")
    op.drop_index("ix_complaints_status", table_name="complaints")
    op.drop_index("ix_complaints_citizen_created", table_name="complaints")
    op.drop_table("complaints")
