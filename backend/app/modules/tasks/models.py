"""Repair plans, department tasks, dependencies, task events and repair evidence (Specs 08 and 09).

A repair plan is a proposal until an authorized supervisor or administrator
approves it. Tasks exist only for approved plans. AI hypotheses are never a
confirmed diagnosis and never authorize physical work on their own.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    false,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.timeutil import utcnow
from app.modules.complaints.models import JSONType

PLAN_PROPOSED = "proposed"
PLAN_SUPERSEDED = "superseded"
PLAN_APPROVED = "approved"
PLAN_STATUSES = (PLAN_PROPOSED, PLAN_SUPERSEDED, PLAN_APPROVED)

TASK_TYPES = ("inspection", "safety", "repair", "verification")
PRIORITY_BANDS = ("critical", "high", "moderate", "low")

PENDING = "pending"
ASSIGNED = "assigned"
BLOCKED = "blocked"
ACKNOWLEDGED = "acknowledged"
IN_PROGRESS = "in_progress"
AWAITING_VERIFICATION = "awaiting_verification"
COMPLETED = "completed"
REJECTED = "rejected"
CANCELLED = "cancelled"
TASK_STATUSES = (PENDING, ASSIGNED, BLOCKED, ACKNOWLEDGED, IN_PROGRESS, AWAITING_VERIFICATION, COMPLETED, REJECTED,
                 CANCELLED)
TERMINAL_STATUSES = (COMPLETED, CANCELLED)
CANCEL_NOT_REQUIRED = "not_required"
CANCEL_INVALID = "invalid"
CANCELLATION_KINDS = (CANCEL_NOT_REQUIRED, CANCEL_INVALID)
DEPENDENCY_KINDS = ("mandatory", "advisory")
EVIDENCE_PHASES = ("before", "during", "after")
TASK_EVENT_TYPES = ("created", "assigned", "acknowledged", "started", "submitted", "verified", "rejected", "cancelled",
                    "blocked", "unblocked", "evidence_added", "evidence_exception")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class RepairPlan(Base):
    __tablename__ = "repair_plans"
    __table_args__ = (
        UniqueConstraint("incident_id", "version", name="uq_repair_plans_incident_version"),
        CheckConstraint(_in("status", PLAN_STATUSES), name="ck_repair_plans_status"),
        CheckConstraint("version >= 1", name="ck_repair_plans_version"),
        # At most one approved plan per incident (duplicate approval prevention).
        Index("uq_repair_plans_one_approved", "incident_id", unique=True,
              sqlite_where=text("status = 'approved'"), postgresql_where=text("status = 'approved'")),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=PLAN_PROPOSED)
    rules_version: Mapped[str] = mapped_column(String(32), nullable=False)
    intelligence_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Validated step list (see dag.py); materialized into tasks only on approval.
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False, default=list)
    basis: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    cross_department: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"),
                                                                nullable=True)
    change_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"),
                                                                 nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class DepartmentTask(Base):
    __tablename__ = "department_tasks"
    __table_args__ = (
        UniqueConstraint("plan_id", "step_key", name="uq_department_tasks_plan_step"),
        CheckConstraint(_in("status", TASK_STATUSES), name="ck_department_tasks_status"),
        CheckConstraint(_in("task_type", TASK_TYPES), name="ck_department_tasks_type"),
        CheckConstraint(_in("priority_band", PRIORITY_BANDS), name="ck_department_tasks_priority"),
        CheckConstraint("cancellation_kind IS NULL OR " + _in("cancellation_kind", CANCELLATION_KINDS),
                        name="ck_department_tasks_cancellation_kind"),
        CheckConstraint("(status = 'cancelled') = (cancellation_kind IS NOT NULL)",
                        name="ck_department_tasks_cancel_consistent"),
        Index("ix_department_tasks_department_status", "department_id", "status"),
        Index("ix_department_tasks_incident", "incident_id"),
        Index("ix_department_tasks_assignee", "assigned_to_user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    reference: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False)
    plan_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("repair_plans.id", ondelete="CASCADE"), nullable=False)
    step_key: Mapped[str] = mapped_column(String(48), nullable=False)
    department_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("departments.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    task_type: Mapped[str] = mapped_column(String(16), nullable=False)
    priority_band: Mapped[str] = mapped_column(String(16), nullable=False, default="moderate")
    mandatory: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    safety: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    conditional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_before: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_after: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=PENDING)
    assigned_to_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"),
                                                                 nullable=True)
    submitted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"),
                                                                  nullable=True)
    verified_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"),
                                                                 nullable=True)
    evidence_exception_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    evidence_exception_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    cancellation_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    work_notes: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    source_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class TaskDependency(Base):
    __tablename__ = "task_dependencies"
    __table_args__ = (
        UniqueConstraint("task_id", "depends_on_task_id", name="uq_task_dependencies_pair"),
        CheckConstraint("task_id <> depends_on_task_id", name="ck_task_dependencies_not_self"),
        CheckConstraint(_in("kind", DEPENDENCY_KINDS), name="ck_task_dependencies_kind"),
        Index("ix_task_dependencies_prerequisite", "depends_on_task_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("department_tasks.id", ondelete="CASCADE"),
                                               nullable=False)
    depends_on_task_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("department_tasks.id", ondelete="CASCADE"),
                                                          nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="mandatory")


class TaskEvent(Base):
    """Append-only task history."""

    __tablename__ = "task_events"
    __table_args__ = (
        CheckConstraint(_in("event_type", TASK_EVENT_TYPES), name="ck_task_events_type"),
        Index("ix_task_events_task_created", "task_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("department_tasks.id", ondelete="CASCADE"),
                                               nullable=False)
    event_type: Mapped[str] = mapped_column(String(24), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"),
                                                           nullable=True)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class TaskEvidence(Base):
    """Repair photo for a task, or a reference to existing complaint evidence (before phase only)."""

    __tablename__ = "task_evidence"
    __table_args__ = (
        CheckConstraint(_in("phase", EVIDENCE_PHASES), name="ck_task_evidence_phase"),
        CheckConstraint("(storage_path IS NOT NULL) <> (source_evidence_id IS NOT NULL)",
                        name="ck_task_evidence_one_source"),
        CheckConstraint("source_evidence_id IS NULL OR phase = 'before'", name="ck_task_evidence_reference_before"),
        Index("ix_task_evidence_task", "task_id", "phase"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("department_tasks.id", ondelete="CASCADE"),
                                               nullable=False)
    phase: Mapped[str] = mapped_column(String(8), nullable=False)
    storage_path: Mapped[str | None] = mapped_column(String(300), unique=True, nullable=True)
    source_evidence_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("evidence.id", ondelete="SET NULL"),
                                                                nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    perceptual_hash: Mapped[str | None] = mapped_column(String(16), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    gps_accuracy_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    uploaded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"),
                                                                 nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
