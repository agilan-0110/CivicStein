"""Versioned incident intelligence results (Spec 07, migration 0008).

One row per (incident, version). Each enqueue increments
`incidents.intelligence_version` and inserts a `pending` row with that version
in the same transaction; the job later updates that row (never inserts a
second one). Results are advisory: hypotheses stay unverified until field
inspection, risks are conditional scenarios and the priority is heuristic.
No column here changes incident workflow state.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, Uuid, false
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.timeutil import utcnow
from app.modules.complaints.models import JSONType

STATUS_PENDING = "pending"
STATUS_COMPLETE = "complete"
STATUS_INSUFFICIENT = "insufficient_evidence"
STATUS_PROVIDER_FAILED = "provider_failed"
STATUS_FAILED = "failed"
STATUS_SUPERSEDED = "superseded"
RESULT_STATUSES = (
    STATUS_PENDING, STATUS_COMPLETE, STATUS_INSUFFICIENT, STATUS_PROVIDER_FAILED, STATUS_FAILED, STATUS_SUPERSEDED,
)
TRIGGER_MEMBERSHIP = "membership_change"
TRIGGER_REANALYSIS = "reanalysis"
TRIGGER_INITIAL = "initial"
TRIGGERS = (TRIGGER_MEMBERSHIP, TRIGGER_REANALYSIS, TRIGGER_INITIAL)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class IncidentIntelligence(Base):
    __tablename__ = "incident_intelligence"
    __table_args__ = (
        UniqueConstraint("incident_id", "version", name="uq_incident_intelligence_incident_version"),
        CheckConstraint(_in("status", RESULT_STATUSES), name="ck_incident_intelligence_status"),
        CheckConstraint(_in("trigger", TRIGGERS), name="ck_incident_intelligence_trigger"),
        CheckConstraint("version >= 1", name="ck_incident_intelligence_version"),
        Index("ix_incident_intelligence_incident_created", "incident_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default=STATUS_PENDING)
    is_stale: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    trigger: Mapped[str] = mapped_column(String(24), nullable=False)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    request_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    context_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    graph_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    knowledge_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    model_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    prompt_version: Mapped[str] = mapped_column(String(40), nullable=False)
    retrieval: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    graph_paths: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    hypotheses: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False, default=list)
    risks: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    priority: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    limitations: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    error_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
