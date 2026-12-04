"""Incident intelligence results, incident priority columns and incident jobs (Spec 07).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-06

- incident_intelligence: one row per (incident_id, version). `status` covers
  pending, complete, insufficient_evidence, provider_failed, failed and
  superseded. JSONB snapshots hold retrieval, graph paths, hypotheses, risks,
  priority and limitations. Results are advisory; nothing here changes
  incident workflow state.
- incidents: `intelligence_version` counter (each enqueue increments it),
  `priority_score`, `priority_band` (checked), `priority_override`, and index
  (status, priority_band) for list sorting and overview counts.
- processing_jobs: `complaint_id` becomes nullable, `incident_id` is added
  (FK incidents, ON DELETE CASCADE) and `ck_processing_jobs_one_target`
  requires exactly one of the two.

Downgrade refuses (raises, deletes nothing) while any incident job exists,
because restoring `complaint_id NOT NULL` would otherwise need to delete them.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RESULT_STATUSES = ("pending", "complete", "insufficient_evidence", "provider_failed", "failed", "superseded")
TRIGGERS = ("membership_change", "reanalysis", "initial")
PRIORITY_BANDS = ("critical", "high", "moderate", "low")
JOB_TARGET_CK = "ck_processing_jobs_one_target"
JOB_INCIDENT_INDEX = "ix_processing_jobs_incident_id"
JOB_INCIDENT_FK = "fk_processing_jobs_incident_id"
BAND_CK = "ck_incidents_priority_band"
PRIORITY_INDEX = "ix_incidents_status_priority_band"


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"))


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _json(name: str, default: str) -> sa.Column:
    return sa.Column(
        name, postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text(f"'{default}'::jsonb")
    )


def upgrade() -> None:
    op.create_table(
        "incident_intelligence",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("incident_id", sa.Uuid(), sa.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("is_stale", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("trigger", sa.String(24), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("request_reason", sa.String(500), nullable=True),
        sa.Column("context_fingerprint", sa.CHAR(64), nullable=True),
        sa.Column("graph_version", sa.String(80), nullable=True),
        sa.Column("knowledge_version", sa.String(40), nullable=True),
        sa.Column("model_provider", sa.String(32), nullable=True),
        sa.Column("model_name", sa.String(80), nullable=True),
        sa.Column("prompt_version", sa.String(40), nullable=False),
        _json("retrieval", "{}"),
        _json("graph_paths", "{}"),
        _json("hypotheses", "[]"),
        _json("risks", "{}"),
        _json("priority", "{}"),
        _json("limitations", "[]"),
        sa.Column("error_code", sa.String(48), nullable=True),
        _now("created_at"),
        _now("updated_at"),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("incident_id", "version", name="uq_incident_intelligence_incident_version"),
        sa.CheckConstraint(_in("status", RESULT_STATUSES), name="ck_incident_intelligence_status"),
        sa.CheckConstraint(_in("trigger", TRIGGERS), name="ck_incident_intelligence_trigger"),
        sa.CheckConstraint("version >= 1", name="ck_incident_intelligence_version"),
    )
    op.create_index(
        "ix_incident_intelligence_incident_created", "incident_intelligence", ["incident_id", "created_at"]
    )

    op.add_column("incidents", sa.Column("intelligence_version", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("incidents", sa.Column("priority_score", sa.Float(), nullable=True))
    op.add_column("incidents", sa.Column("priority_band", sa.String(16), nullable=True))
    op.add_column(
        "incidents", sa.Column("priority_override", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.create_check_constraint(BAND_CK, "incidents", "priority_band IS NULL OR " + _in("priority_band", PRIORITY_BANDS))
    op.create_index(PRIORITY_INDEX, "incidents", ["status", "priority_band"])

    op.alter_column("processing_jobs", "complaint_id", existing_type=sa.Uuid(), nullable=True)
    op.add_column("processing_jobs", sa.Column("incident_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        JOB_INCIDENT_FK, "processing_jobs", "incidents", ["incident_id"], ["id"], ondelete="CASCADE"
    )
    op.create_check_constraint(JOB_TARGET_CK, "processing_jobs", "(complaint_id IS NULL) <> (incident_id IS NULL)")
    op.create_index(JOB_INCIDENT_INDEX, "processing_jobs", ["incident_id"])


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM processing_jobs WHERE incident_id IS NOT NULL) THEN "
        "RAISE EXCEPTION 'Cannot downgrade 0008: incident intelligence jobs exist in processing_jobs. "
        "Remove them deliberately before downgrading; this migration deletes nothing.'; "
        "END IF; END $$;"
    )
    op.drop_index(JOB_INCIDENT_INDEX, table_name="processing_jobs")
    op.drop_constraint(JOB_TARGET_CK, "processing_jobs", type_="check")
    op.drop_constraint(JOB_INCIDENT_FK, "processing_jobs", type_="foreignkey")
    op.drop_column("processing_jobs", "incident_id")
    op.alter_column("processing_jobs", "complaint_id", existing_type=sa.Uuid(), nullable=False)

    op.drop_index(PRIORITY_INDEX, table_name="incidents")
    op.drop_constraint(BAND_CK, "incidents", type_="check")
    op.drop_column("incidents", "priority_override")
    op.drop_column("incidents", "priority_band")
    op.drop_column("incidents", "priority_score")
    op.drop_column("incidents", "intelligence_version")

    op.drop_index("ix_incident_intelligence_incident_created", table_name="incident_intelligence")
    op.drop_table("incident_intelligence")
