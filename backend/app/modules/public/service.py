"""Sanitized public incident views (Spec 10).

Only aggregate, public-safe fields leave this module: incident reference, domains,
derived public status, location rounded to 3 decimals (about 110 m), report count,
task progress counts per department, milestone times and a staff-published notice.
Never: complaint references or text, citizen identity, credentials, evidence,
exact coordinates, priority, intelligence, hypotheses, task notes or staff names.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Sequence

from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.modules.departments.models import Department
from app.modules.incidents.models import INCIDENT_CLOSED, INCIDENT_OPEN, Incident, IncidentComplaint
from app.modules.incidents.service import MAX_DOMAINS
from app.modules.tasks.models import (
    ACKNOWLEDGED, AWAITING_VERIFICATION, CANCELLED, COMPLETED, IN_PROGRESS, PLAN_APPROVED, REJECTED, DepartmentTask,
    RepairPlan,
)

PUBLIC_DECIMALS = 3
SAFETY_ADVICE = "Keep away from the hazard and contact emergency or utility services."
DISCLAIMER = ("CivicStein is a simulated municipal workflow for demonstration. It is not an official government or "
              "emergency service. Locations are approximate.")
PUBLIC_STATUSES = ("reported", "repair_planned", "repair_in_progress", "awaiting_verification", "resolved")


class DepartmentProgress(BaseModel):
    department: str
    not_started: int
    in_progress: int
    done: int


class Milestone(BaseModel):
    code: str
    label: str
    at: datetime


class PublicIncident(BaseModel):
    reference: str
    primary_domain: str | None
    domains: list[str]
    public_status: str
    latitude: float
    longitude: float
    report_count: int
    progress: list[DepartmentProgress]
    opened_at: datetime
    closed_at: datetime | None
    public_notice: str | None
    safety_advice: str | None


class PublicIncidentList(BaseModel):
    items: list[PublicIncident]
    total: int
    page: int
    page_size: int
    disclaimer: str = DISCLAIMER


class PublicIncidentDetail(PublicIncident):
    milestones: list[Milestone]
    disclaimer: str = DISCLAIMER


def _coarse(value: float) -> float:
    return round(float(value), PUBLIC_DECIMALS)


def _state(status: str) -> str:
    if status in (COMPLETED, CANCELLED):
        return "done"
    if status in (ACKNOWLEDGED, IN_PROGRESS, AWAITING_VERIFICATION, REJECTED):
        return "in_progress"
    return "not_started"


def public_status(incident_status: str, has_plan: bool, task_statuses: Sequence[str]) -> str:
    if incident_status == INCIDENT_CLOSED:
        return "resolved"
    if not has_plan:
        return "reported"
    open_ = [s for s in task_statuses if s not in (COMPLETED, CANCELLED)]
    if open_ and all(s == AWAITING_VERIFICATION for s in open_):
        return "awaiting_verification"
    if any(_state(s) != "not_started" for s in task_statuses):
        return "repair_in_progress"
    return "repair_planned"


async def _build(session: AsyncSession, incidents: Sequence[Incident]) -> list[dict[str, Any]]:
    ids = [i.id for i in incidents]
    if not ids:
        return []
    counts = dict((await session.execute(
        select(IncidentComplaint.incident_id, func.count()).where(
            IncidentComplaint.incident_id.in_(ids), IncidentComplaint.removed_at.is_(None))
        .group_by(IncidentComplaint.incident_id))).all())
    planned = set(await session.scalars(select(RepairPlan.incident_id).where(
        RepairPlan.incident_id.in_(ids), RepairPlan.status == PLAN_APPROVED)))
    names = dict((await session.execute(select(Department.id, Department.name))).all())
    tasks: dict[uuid.UUID, list[tuple[str, str]]] = {}
    for inc_id, dept_id, status in (await session.execute(
            select(DepartmentTask.incident_id, DepartmentTask.department_id, DepartmentTask.status)
            .join(RepairPlan, RepairPlan.id == DepartmentTask.plan_id)
            .where(DepartmentTask.incident_id.in_(ids), RepairPlan.status == PLAN_APPROVED))).all():
        tasks.setdefault(inc_id, []).append((names.get(dept_id, "Department"), status))
    out = []
    for inc in incidents:
        rows = tasks.get(inc.id, [])
        progress: dict[str, dict[str, int]] = {}
        for dept, status in rows:
            bucket = progress.setdefault(dept, {"not_started": 0, "in_progress": 0, "done": 0})
            bucket[_state(status)] += 1
        out.append(dict(
            reference=inc.reference, primary_domain=inc.primary_domain, domains=list(inc.domains or []),
            public_status=public_status(inc.status, inc.id in planned, [s for _, s in rows]),
            latitude=_coarse(inc.centroid_latitude), longitude=_coarse(inc.centroid_longitude),
            report_count=int(counts.get(inc.id, 0)),
            progress=[DepartmentProgress(department=d, **v) for d, v in sorted(progress.items())],
            opened_at=inc.created_at, closed_at=inc.closed_at, public_notice=inc.public_notice,
            safety_advice=SAFETY_ADVICE if inc.public_notice else None,
        ))
    return out


def _visible():
    return (Incident.status.in_((INCIDENT_OPEN, INCIDENT_CLOSED)), Incident.centroid_latitude.is_not(None),
            Incident.centroid_longitude.is_not(None))


async def list_public(session: AsyncSession, *, domain: str | None, status: str | None, page: int,
                      page_size: int) -> PublicIncidentList:
    conditions = list(_visible())
    if domain:
        # Any involved department, not only the primary one (portable JSON index filter, as in incidents).
        conditions.append(or_(*[Incident.domains[i].as_string() == domain for i in range(MAX_DOMAINS)]))
    rows = list(await session.scalars(select(Incident).where(*conditions)
                                      .order_by(Incident.updated_at.desc(), Incident.id)))
    built = await _build(session, rows)
    if status:
        built = [b for b in built if b["public_status"] == status]
    total = len(built)
    page_rows = built[(page - 1) * page_size: page * page_size]
    return PublicIncidentList(items=[PublicIncident(**b) for b in page_rows], total=total, page=page,
                              page_size=page_size)


async def public_detail(session: AsyncSession, reference: str) -> PublicIncidentDetail:
    incident = await session.scalar(select(Incident).where(
        Incident.reference == (reference or "").strip().upper()[:20], *_visible()))
    if incident is None:
        raise NotFoundError("Incident not found.")
    (built,) = await _build(session, [incident])
    milestones = [Milestone(code="reported", label="Reports grouped into an incident", at=incident.created_at)]
    approved_at = await session.scalar(select(RepairPlan.approved_at).where(
        RepairPlan.incident_id == incident.id, RepairPlan.status == PLAN_APPROVED))
    if approved_at:
        milestones.append(Milestone(code="plan_approved", label="Repair plan approved by department staff",
                                    at=approved_at))
    if incident.closed_at:
        milestones.append(Milestone(code="resolved", label="Repairs verified and incident closed",
                                    at=incident.closed_at))
    return PublicIncidentDetail(**built, milestones=milestones)
