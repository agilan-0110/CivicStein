"""Repair plans, department tasks, dependencies, task events, repair evidence, closure (Specs 08 to 10).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-07

- repair_plans: versioned proposals; partial unique index allows one approved plan per incident.
- department_tasks: one row per approved step; status, cancellation and evidence-requirement checks.
- task_dependencies: prerequisite edges (mandatory or advisory); no self edges.
- task_events: append-only task history.
- task_evidence: repair photos (private storage path) or a reference to existing complaint evidence.
- incidents: status may be `closed`; closure record columns and a staff-published public notice.
- incident_events: new event types plan_approved, closed and public_notice.

Additive only. Downgrade refuses (raises, deletes nothing) while any repair plan or closed incident exists.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_INCIDENT_STATUSES = ("open", "merged")
NEW_INCIDENT_STATUSES = ("open", "merged", "closed")
OLD_EVENT_TYPES = ("created", "auto_grouped", "approved", "rejected", "merged", "split")
NEW_EVENT_TYPES = (*OLD_EVENT_TYPES, "plan_approved", "closed", "public_notice")
PLAN_STATUSES = ("proposed", "superseded", "approved")
TASK_TYPES = ("inspection", "safety", "repair", "verification")
PRIORITY_BANDS = ("critical", "high", "moderate", "low")
TASK_STATUSES = ("pending", "assigned", "blocked", "acknowledged", "in_progress", "awaiting_verification",
                 "completed", "rejected", "cancelled")
CANCELLATION_KINDS = ("not_required", "invalid")
DEPENDENCY_KINDS = ("mandatory", "advisory")
EVIDENCE_PHASES = ("before", "during", "after")
TASK_EVENT_TYPES = ("created", "assigned", "acknowledged", "started", "submitted", "verified", "rejected", "cancelled",
                    "blocked", "unblocked", "evidence_added", "evidence_exception")


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"))


def _ts(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=True)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _json(name: str, default: str) -> sa.Column:
    return sa.Column(
        name, postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text(f"'{default}'::jsonb")
    )


def _user(name: str) -> sa.Column:
    return sa.Column(name, sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    # incidents: closed status, closure record and public notice
    op.drop_constraint("ck_incidents_status", "incidents", type_="check")
    op.create_check_constraint("ck_incidents_status", "incidents", _in("status", NEW_INCIDENT_STATUSES))
    op.add_column("incidents", _ts("closed_at"))
    op.add_column("incidents", _user("closed_by_user_id"))
    op.add_column("incidents", sa.Column("closure_reason", sa.String(500), nullable=True))
    op.add_column("incidents", sa.Column("public_notice", sa.String(280), nullable=True))
    op.add_column("incidents", _ts("public_notice_updated_at"))
    op.drop_constraint("ck_incident_events_type", "incident_events", type_="check")
    op.create_check_constraint("ck_incident_events_type", "incident_events", _in("event_type", NEW_EVENT_TYPES))

    op.create_table(
        "repair_plans",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("incident_id", sa.Uuid(), sa.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="proposed"),
        sa.Column("rules_version", sa.String(32), nullable=False),
        sa.Column("intelligence_version", sa.Integer(), nullable=True),
        _json("steps", "[]"),
        _json("basis", "{}"),
        sa.Column("cross_department", sa.Boolean(), nullable=False, server_default=sa.false()),
        _user("created_by_user_id"),
        sa.Column("change_reason", sa.String(500), nullable=True),
        _user("approved_by_user_id"),
        _ts("approved_at"),
        sa.Column("approval_reason", sa.String(500), nullable=True),
        _now("created_at"),
        sa.UniqueConstraint("incident_id", "version", name="uq_repair_plans_incident_version"),
        sa.CheckConstraint(_in("status", PLAN_STATUSES), name="ck_repair_plans_status"),
        sa.CheckConstraint("version >= 1", name="ck_repair_plans_version"),
    )
    op.create_index("uq_repair_plans_one_approved", "repair_plans", ["incident_id"], unique=True,
                    postgresql_where=sa.text("status = 'approved'"))

    op.create_table(
        "department_tasks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("reference", sa.String(20), nullable=False, unique=True),
        sa.Column("incident_id", sa.Uuid(), sa.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("repair_plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("step_key", sa.String(48), nullable=False),
        sa.Column("department_id", sa.Uuid(), sa.ForeignKey("departments.id"), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("task_type", sa.String(16), nullable=False),
        sa.Column("priority_band", sa.String(16), nullable=False, server_default="moderate"),
        sa.Column("mandatory", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("safety", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("conditional", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("requires_before", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("requires_after", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        _user("assigned_to_user_id"),
        _user("submitted_by_user_id"),
        _user("verified_by_user_id"),
        sa.Column("evidence_exception_reason", sa.String(500), nullable=True),
        _user("evidence_exception_by_user_id"),
        sa.Column("cancellation_kind", sa.String(16), nullable=True),
        sa.Column("status_reason", sa.String(500), nullable=True),
        sa.Column("work_notes", sa.String(2000), nullable=True),
        _json("source_refs", "[]"),
        _now("created_at"),
        _ts("assigned_at"), _ts("acknowledged_at"), _ts("started_at"), _ts("submitted_at"), _ts("completed_at"),
        _now("updated_at"),
        sa.UniqueConstraint("plan_id", "step_key", name="uq_department_tasks_plan_step"),
        sa.CheckConstraint(_in("status", TASK_STATUSES), name="ck_department_tasks_status"),
        sa.CheckConstraint(_in("task_type", TASK_TYPES), name="ck_department_tasks_type"),
        sa.CheckConstraint(_in("priority_band", PRIORITY_BANDS), name="ck_department_tasks_priority"),
        sa.CheckConstraint("cancellation_kind IS NULL OR " + _in("cancellation_kind", CANCELLATION_KINDS),
                           name="ck_department_tasks_cancellation_kind"),
        sa.CheckConstraint("(status = 'cancelled') = (cancellation_kind IS NOT NULL)",
                           name="ck_department_tasks_cancel_consistent"),
    )
    op.create_index("ix_department_tasks_department_status", "department_tasks", ["department_id", "status"])
    op.create_index("ix_department_tasks_incident", "department_tasks", ["incident_id"])
    op.create_index("ix_department_tasks_assignee", "department_tasks", ["assigned_to_user_id"])

    op.create_table(
        "task_dependencies",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("task_id", sa.Uuid(), sa.ForeignKey("department_tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("depends_on_task_id", sa.Uuid(), sa.ForeignKey("department_tasks.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("kind", sa.String(16), nullable=False, server_default="mandatory"),
        sa.UniqueConstraint("task_id", "depends_on_task_id", name="uq_task_dependencies_pair"),
        sa.CheckConstraint("task_id <> depends_on_task_id", name="ck_task_dependencies_not_self"),
        sa.CheckConstraint(_in("kind", DEPENDENCY_KINDS), name="ck_task_dependencies_kind"),
    )
    op.create_index("ix_task_dependencies_prerequisite", "task_dependencies", ["depends_on_task_id"])

    op.create_table(
        "task_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("task_id", sa.Uuid(), sa.ForeignKey("department_tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_type", sa.String(24), nullable=False),
        sa.Column("from_status", sa.String(24), nullable=True),
        sa.Column("to_status", sa.String(24), nullable=True),
        _user("actor_user_id"),
        sa.Column("reason", sa.String(500), nullable=True),
        _json("detail", "{}"),
        _now("created_at"),
        sa.CheckConstraint(_in("event_type", TASK_EVENT_TYPES), name="ck_task_events_type"),
    )
    op.create_index("ix_task_events_task_created", "task_events", ["task_id", "created_at"])

    op.create_table(
        "task_evidence",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("task_id", sa.Uuid(), sa.ForeignKey("department_tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("phase", sa.String(8), nullable=False),
        sa.Column("storage_path", sa.String(300), nullable=True, unique=True),
        sa.Column("source_evidence_id", sa.Uuid(), sa.ForeignKey("evidence.id", ondelete="SET NULL"), nullable=True),
        sa.Column("content_type", sa.String(64), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("sha256", sa.CHAR(64), nullable=True),
        sa.Column("perceptual_hash", sa.String(16), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("gps_accuracy_m", sa.Float(), nullable=True),
        _ts("captured_at"),
        sa.Column("notes", sa.String(1000), nullable=True),
        _user("uploaded_by_user_id"),
        _now("created_at"),
        sa.CheckConstraint(_in("phase", EVIDENCE_PHASES), name="ck_task_evidence_phase"),
        sa.CheckConstraint("(storage_path IS NOT NULL) <> (source_evidence_id IS NOT NULL)",
                           name="ck_task_evidence_one_source"),
        sa.CheckConstraint("source_evidence_id IS NULL OR phase = 'before'", name="ck_task_evidence_reference_before"),
    )
    op.create_index("ix_task_evidence_task", "task_evidence", ["task_id", "phase"])


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM repair_plans) OR EXISTS (SELECT 1 FROM incidents WHERE status = 'closed') "
        "OR EXISTS (SELECT 1 FROM incident_events WHERE event_type IN ('plan_approved', 'closed', 'public_notice')) "
        "THEN RAISE EXCEPTION 'Cannot downgrade 0009: repair plans, closed incidents or repair events exist. "
        "This migration deletes nothing.'; END IF; END $$;"
    )
    for table, index in (("task_evidence", "ix_task_evidence_task"), ("task_events", "ix_task_events_task_created"),
                         ("task_dependencies", "ix_task_dependencies_prerequisite")):
        op.drop_index(index, table_name=table)
        op.drop_table(table)
    for index in ("ix_department_tasks_assignee", "ix_department_tasks_incident",
                  "ix_department_tasks_department_status"):
        op.drop_index(index, table_name="department_tasks")
    op.drop_table("department_tasks")
    op.drop_index("uq_repair_plans_one_approved", table_name="repair_plans")
    op.drop_table("repair_plans")
    op.drop_constraint("ck_incident_events_type", "incident_events", type_="check")
    op.create_check_constraint("ck_incident_events_type", "incident_events", _in("event_type", OLD_EVENT_TYPES))
    for column in ("public_notice_updated_at", "public_notice", "closure_reason", "closed_by_user_id", "closed_at"):
        op.drop_column("incidents", column)
    op.drop_constraint("ck_incidents_status", "incidents", type_="check")
    op.create_check_constraint("ck_incidents_status", "incidents", _in("status", OLD_INCIDENT_STATUSES))
