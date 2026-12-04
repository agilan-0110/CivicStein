"""Incidents, memberships, correlation candidates and incident events (Spec 05).

Grouping is advisory organisation of complaints. It never records a root
cause and never authorizes a repair plan. Membership history is retained:
removing a complaint sets `removed_at` instead of deleting the row, and a
partial unique index allows at most one active membership per complaint.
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
    UniqueConstraint,
    Uuid,
    false,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.timeutil import utcnow
from app.modules.complaints.models import JSONType

# `merged` incidents keep their history but hold no active membership and are
# excluded from every active-incident query (Requirements 4.6, 4.7).
INCIDENT_OPEN = "open"
INCIDENT_MERGED = "merged"
# Spec 09 (migration 0009): `closed` after the closure gate passes. Closed
# incidents keep their memberships as history and, like merged incidents, are
# excluded from active-incident queries because those filter on `open`.
INCIDENT_CLOSED = "closed"
INCIDENT_STATUSES = (INCIDENT_OPEN, INCIDENT_MERGED, INCIDENT_CLOSED)
MEMBERSHIP_SOURCES = ("seed", "auto", "approved", "merge", "split")
CANDIDATE_STATUSES = ("proposed", "auto_approved", "approved", "rejected", "not_eligible")
ACTOR_TYPES = ("system", "user")
EVENT_TYPES = ("created", "auto_grouped", "approved", "rejected", "merged", "split",
               "plan_approved", "closed", "public_notice")
PRIORITY_BANDS = ("critical", "high", "moderate", "low")

_ACTIVE = "removed_at IS NULL"


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class Incident(Base):
    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint(_in("status", INCIDENT_STATUSES), name="ck_incidents_status"),
        CheckConstraint(_in("created_by_type", ACTOR_TYPES), name="ck_incidents_created_by_type"),
        CheckConstraint("merged_into_id IS NULL OR merged_into_id <> id", name="ck_incidents_not_self_merged"),
        # status = 'merged' if and only if merged_into_id is set (migration 0006).
        CheckConstraint(
            "(status = 'merged') = (merged_into_id IS NOT NULL)", name="ck_incidents_merged_consistent"
        ),
        Index("ix_incidents_status_updated", "status", "updated_at"),
        Index("ix_incidents_merged_into", "merged_into_id"),
        # Spec 07 (migration 0008): heuristic priority for list sorting and overview counts.
        CheckConstraint(
            "priority_band IS NULL OR " + _in("priority_band", PRIORITY_BANDS), name="ck_incidents_priority_band"
        ),
        Index("ix_incidents_status_priority_band", "status", "priority_band"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    # Readable, unique reference such as INC-2026-7KQ4M2XA. Complaint references never change.
    reference: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    domains: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    primary_domain: Mapped[str | None] = mapped_column(String(32), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    centroid_latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    centroid_longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True
    )
    created_by_type: Mapped[str] = mapped_column(String(16), nullable=False, default="system")
    # Spec 07: incremented by each intelligence enqueue; written with the result.
    intelligence_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    priority_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    priority_band: Mapped[str | None] = mapped_column(String(16), nullable=True)
    priority_override: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    # Spec 09/10 (migration 0009): closure record and staff-published public safety notice.
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    closure_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    public_notice: Mapped[str | None] = mapped_column(String(280), nullable=True)
    public_notice_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class IncidentComplaint(Base):
    __tablename__ = "incident_complaints"
    __table_args__ = (
        CheckConstraint(_in("source", MEMBERSHIP_SOURCES), name="ck_incident_complaints_source"),
        # At most one active membership per complaint (Requirement 3.6).
        Index(
            "uq_incident_complaints_active_complaint",
            "complaint_id",
            unique=True,
            sqlite_where=text(_ACTIVE),
            postgresql_where=text(_ACTIVE),
        ),
        Index("ix_incident_complaints_incident", "incident_id", "removed_at"),
        Index("ix_incident_complaints_complaint", "complaint_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False)
    complaint_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    added_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    removed_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    removed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class CorrelationCandidate(Base):
    """A scored complaint pair. Scores are heuristics, not probabilities."""

    __tablename__ = "correlation_candidates"
    __table_args__ = (
        UniqueConstraint(
            "complaint_id", "related_complaint_id", "engine_version", name="uq_correlation_candidates_pair_version"
        ),
        CheckConstraint(_in("status", CANDIDATE_STATUSES), name="ck_correlation_candidates_status"),
        CheckConstraint("complaint_id <> related_complaint_id", name="ck_correlation_candidates_distinct"),
        CheckConstraint("total_score >= 0 AND total_score <= 1", name="ck_correlation_candidates_total_range"),
        Index("ix_correlation_candidates_status_created", "status", "created_at"),
        Index("ix_correlation_candidates_related", "related_complaint_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    complaint_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False)
    related_complaint_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False
    )
    engine_version: Mapped[str] = mapped_column(String(32), nullable=False)
    rules_version: Mapped[str] = mapped_column(String(32), nullable=False)
    total_score: Mapped[float] = mapped_column(Float, nullable=False)
    # {component: {"score": float | None, "weight": float, "evidence": {...}}}.
    components: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    missing: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    auto_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cross_category: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    distance_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="proposed")
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class IncidentEvent(Base):
    """Append-only incident history (grouping, decisions, merges, splits)."""

    __tablename__ = "incident_events"
    __table_args__ = (
        CheckConstraint(_in("event_type", EVENT_TYPES), name="ck_incident_events_type"),
        CheckConstraint(_in("actor_type", ACTOR_TYPES), name="ck_incident_events_actor_type"),
        Index("ix_incident_events_incident_created", "incident_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False)
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("correlation_candidates.id", ondelete="SET NULL"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(24), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
