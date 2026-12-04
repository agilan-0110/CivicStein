"""Repair plans, department tasks, repair evidence and verified closure (Specs 08 and 09).

Server-side rules:
- Staff only (citizens and guests never reach this module).
- View a task: its owning department, a department in its incident's domains, or an administrator.
- Act on a task (acknowledge, start, submit, add evidence): staff of the owning department or an administrator.
- Manage a task (assign, verify, reject, cancel, evidence exception): supervisor of the owning department or admin.
- Propose a plan: any staff who can see the incident. Revise or approve: a supervisor of a department involved
  in the plan or the incident, or an administrator. Plans never authorize work until approved.
- Every change writes a task or incident event and an audit entry in the same transaction.
- Lock order: incident, plan, tasks by id.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable, Sequence

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AppValidationError, ConflictError, ForbiddenError, NotFoundError
from app.core.timeutil import as_utc, utcnow
from app.modules.audit import service as audit
from app.modules.complaints.media import validate_photo
from app.modules.complaints.models import Complaint, ComplaintStatusHistory, Evidence
from app.modules.departments.models import Department
from app.modules.incidents import repository as incident_repo
from app.modules.incidents.models import INCIDENT_CLOSED, INCIDENT_OPEN, Incident, IncidentComplaint, IncidentEvent
from app.modules.incidents.service import StaffScope, complaint_domain, get_incident
from app.modules.tasks import dag
from app.modules.tasks.models import (
    ACKNOWLEDGED, ASSIGNED, AWAITING_VERIFICATION, BLOCKED, CANCEL_NOT_REQUIRED, CANCELLED, COMPLETED, IN_PROGRESS,
    PENDING, PLAN_APPROVED, PLAN_PROPOSED, PLAN_SUPERSEDED, REJECTED, TERMINAL_STATUSES, DepartmentTask, RepairPlan,
    TaskDependency, TaskEvent, TaskEvidence,
)
from app.modules.tasks.planner import PROPOSAL_NOTE, RULES_VERSION, propose_steps
from app.modules.tasks.schemas import (
    Assignee, ClosureCheck, ClosureResult, EvidenceItem, Gate, GraphDependency, GraphTask, NoticeResult, PlanList,
    PlanRead, RepairGraph, SlaRead, TaskDetail, TaskEventRead, TaskLink, TaskPermissions, TaskSummary,
)
from app.modules.users.models import User

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ACTIVE_WORK = (ACKNOWLEDGED, IN_PROGRESS, AWAITING_VERIFICATION, REJECTED)
COMPLAINT_IN_REPAIR = "in_repair"
COMPLAINT_RESOLVED = "resolved"
NOTE_PLAN_APPROVED = "A coordinated repair plan was approved. The responsible departments will schedule the work."
NOTE_RESOLVED = "Repair work was verified and the linked incident was closed."

# Allowed transitions (Requirement 2.1). Cancellation is handled separately.
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "acknowledge": (PENDING, ASSIGNED),
    "start": (ACKNOWLEDGED, REJECTED),
    "submit": (IN_PROGRESS,),
    "verify": (AWAITING_VERIFICATION,),
    "reject": (AWAITING_VERIFICATION,),
}
ACTION_TARGET = {"acknowledge": ACKNOWLEDGED, "start": IN_PROGRESS, "submit": AWAITING_VERIFICATION,
                 "verify": COMPLETED, "reject": REJECTED}
ACTION_EVENT = {"acknowledge": "acknowledged", "start": "started", "submit": "submitted", "verify": "verified",
                "reject": "rejected"}
MANAGE_ACTIONS = {"verify", "reject"}


# ------------------------------------------------------------------ #
# Departments and scope
# ------------------------------------------------------------------ #


@dataclass(frozen=True)
class Departments:
    by_code: dict[str, uuid.UUID]
    code_of: dict[uuid.UUID, str]
    name_of: dict[uuid.UUID, str]


async def departments(session: AsyncSession) -> Departments:
    rows = (await session.execute(select(Department.id, Department.code, Department.name))).all()
    return Departments({c: i for i, c, _ in rows}, {i: c for i, c, _ in rows}, {i: n for i, _, n in rows})


def _is_supervisor(scope: StaffScope) -> bool:
    return scope.user.role in ("supervisor", "admin")


def can_act(scope: StaffScope, dept_code: str) -> bool:
    return scope.is_admin or scope.department_code == dept_code


def can_manage(scope: StaffScope, dept_code: str) -> bool:
    return scope.is_admin or (scope.user.role == "supervisor" and scope.department_code == dept_code)


def can_view(scope: StaffScope, dept_code: str, incident: Incident) -> bool:
    return scope.is_admin or scope.department_code == dept_code or scope.sees(incident.domains)


def _supervisor_of(scope: StaffScope, codes: Iterable[str]) -> bool:
    return scope.is_admin or (scope.user.role == "supervisor" and scope.department_code in set(codes))


async def _commit_or_conflict(session: AsyncSession, message: str = "Another change was saved first. Reload.") -> None:
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise ConflictError(message) from None


async def _incident_for_plans(session: AsyncSession, scope: StaffScope, reference: str, *, lock: bool = False
                              ) -> Incident:
    """Incidents are visible to staff whose department is in the incident domains, or who own a task in it."""
    try:
        return await get_incident(session, scope, reference, lock=lock)
    except NotFoundError:
        if scope.department_code is None:
            raise
        incident = await session.scalar(select(Incident).where(Incident.reference == (reference or "").strip().upper()))
        if incident is None:
            raise
        dept_id = (await departments(session)).by_code.get(scope.department_code)
        owns = await session.scalar(select(func.count()).select_from(DepartmentTask).where(
            DepartmentTask.incident_id == incident.id, DepartmentTask.department_id == dept_id))
        if not owns:
            raise
        if lock:
            incident = await incident_repo.lock_incident(session, incident.id)
        return incident


# ------------------------------------------------------------------ #
# Plans
# ------------------------------------------------------------------ #


def _plan_departments(steps: Sequence[dict[str, Any]]) -> list[str]:
    return sorted({s["department"] for s in steps})


def _plan_read(incident: Incident, plan: RepairPlan) -> PlanRead:
    steps = dag.parse_steps(plan.steps)
    return PlanRead(
        incident_reference=incident.reference, version=plan.version, status=plan.status,
        rules_version=plan.rules_version, intelligence_version=plan.intelligence_version,
        cross_department=plan.cross_department, departments=_plan_departments(plan.steps), steps=plan.steps,
        stages=dag.stages(steps), basis=plan.basis or {}, change_reason=plan.change_reason,
        approved_at=plan.approved_at, approval_reason=plan.approval_reason, created_at=plan.created_at,
        note=PROPOSAL_NOTE,
    )


async def _plans(session: AsyncSession, incident_id: uuid.UUID) -> list[RepairPlan]:
    return list(await session.scalars(select(RepairPlan).where(RepairPlan.incident_id == incident_id)
                                      .order_by(RepairPlan.version.desc())))


async def list_plans(session: AsyncSession, scope: StaffScope, reference: str) -> PlanList:
    incident = await _incident_for_plans(session, scope, reference)
    plans = await _plans(session, incident.id)
    approved = any(p.status == PLAN_APPROVED for p in plans)
    open_ = incident.status == INCIDENT_OPEN
    latest = plans[0] if plans else None
    codes = set(incident.domains or []) | set(_plan_departments(latest.steps) if latest else [])
    return PlanList(incident_reference=incident.reference, items=[_plan_read(incident, p) for p in plans],
                    can_propose=open_ and not approved and scope.sees(incident.domains),
                    can_approve=open_ and not approved and latest is not None and latest.status == PLAN_PROPOSED
                    and _supervisor_of(scope, codes))


async def _latest_intelligence(session: AsyncSession, incident_id: uuid.UUID):
    from app.intelligence.reasoning.models import STATUS_PENDING, STATUS_SUPERSEDED, IncidentIntelligence

    return await session.scalar(select(IncidentIntelligence).where(
        IncidentIntelligence.incident_id == incident_id,
        IncidentIntelligence.status.not_in((STATUS_PENDING, STATUS_SUPERSEDED)),
    ).order_by(IncidentIntelligence.version.desc()).limit(1))


async def _observed(session: AsyncSession, incident_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await session.scalars(select(Complaint).join(IncidentComplaint, IncidentComplaint.complaint_id == Complaint.id)
                                 .where(IncidentComplaint.incident_id == incident_id,
                                        IncidentComplaint.removed_at.is_(None))
                                 .order_by(Complaint.received_at))
    return [{"complaint_reference": c.reference, "domain": complaint_domain(c),
             "received_at": as_utc(c.received_at).isoformat()} for c in rows]


def _open_or_conflict(incident: Incident) -> None:
    if incident.status != INCIDENT_OPEN:
        raise ConflictError(f"The incident is {incident.status}; repair plans can no longer change.")


async def _supersede_proposed(session: AsyncSession, incident_id: uuid.UUID) -> int:
    plans = await _plans(session, incident_id)
    if any(p.status == PLAN_APPROVED for p in plans):
        raise ConflictError("This incident already has an approved repair plan.")
    for p in plans:
        if p.status == PLAN_PROPOSED:
            p.status = PLAN_SUPERSEDED
    await session.flush()
    return (plans[0].version if plans else 0) + 1


async def propose_plan(session: AsyncSession, scope: StaffScope, reference: str, *,
                       departments: Sequence[str] | None = None, reason: str | None = None) -> PlanRead:
    """Template proposal for the incident's domains, or for a supervisor-corrected department set.

    AI classification is advisory and can miss a department (for example a leak reported as road damage).
    A supervisor of an involved department, or an administrator, may regenerate the proposal for the
    departments they judge involved; the same source-backed templates are used and the override is audited.
    """
    incident = await get_incident(session, scope, reference, lock=True)
    _open_or_conflict(incident)
    from app.knowledge.graph import get_knowledge_graph

    domains = list(incident.domains or [])
    if departments is not None:
        if not _supervisor_of(scope, set(domains) | set(departments)):
            raise ForbiddenError("Correcting departments needs a supervisor of an involved department or an "
                                 "administrator.")
        if not (reason or "").strip():
            raise AppValidationError("A reason is required when correcting the departments involved.")
        domains = sorted(set(departments))
    intelligence = await _latest_intelligence(session, incident.id)
    observed = await _observed(session, incident.id)
    steps, basis = propose_steps(domains=domains, band=incident.priority_band,
                                 intelligence=intelligence, graph=get_knowledge_graph(), observed=observed)
    if departments is not None:
        basis["department_override"] = {"incident_domains": sorted(incident.domains or []), "departments": domains,
                                        "reason": reason}
    version = await _supersede_proposed(session, incident.id)
    raw = [s.model_dump() for s in steps]
    plan = RepairPlan(incident_id=incident.id, version=version, status=PLAN_PROPOSED, rules_version=RULES_VERSION,
                      intelligence_version=intelligence.version if intelligence is not None else None,
                      steps=raw, basis=basis, cross_department=len(_plan_departments(raw)) > 1,
                      created_by_user_id=scope.user.id,
                      change_reason=reason if departments is not None else "Generated from templates")
    session.add(plan)
    await session.flush()
    await audit.record(session, action_code="repair_plan.proposed", actor_user_id=scope.user.id,
                       detail={"incident": incident.reference, "version": version, "steps": len(raw),
                               "department_override": domains if departments is not None else None,
                               "reason": reason if departments is not None else None})
    await _commit_or_conflict(session)
    return _plan_read(incident, plan)


async def _current_proposed(session: AsyncSession, incident: Incident, version: int, *, lock: bool) -> RepairPlan:
    query = select(RepairPlan).where(RepairPlan.incident_id == incident.id, RepairPlan.version == version)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    plan = await session.scalar(query)
    if plan is None:
        raise NotFoundError("Repair plan version not found.")
    if plan.status != PLAN_PROPOSED:
        raise ConflictError(f"Plan version {version} is {plan.status}, not proposed.")
    return plan


def _require_plan_supervisor(scope: StaffScope, incident: Incident, steps: Sequence[dict[str, Any]]) -> None:
    if not _supervisor_of(scope, set(incident.domains or []) | set(_plan_departments(steps))):
        raise ForbiddenError("A supervisor of a department involved in the plan or an administrator is required.")


async def revise_plan(session: AsyncSession, scope: StaffScope, reference: str, version: int,
                      steps_raw: list[dict[str, Any]], reason: str) -> PlanRead:
    incident = await get_incident(session, scope, reference, lock=True)
    _open_or_conflict(incident)
    old = await _current_proposed(session, incident, version, lock=True)
    try:
        steps = dag.parse_steps(steps_raw)
    except dag.PlanValidationError as exc:
        raise AppValidationError("The plan is not valid.", detail={"problems": [p.__dict__ for p in exc.problems]}
                                 ) from None
    raw = [s.model_dump() for s in steps]
    _require_plan_supervisor(scope, incident, [*old.steps, *raw])
    new_version = await _supersede_proposed(session, incident.id)
    plan = RepairPlan(incident_id=incident.id, version=new_version, status=PLAN_PROPOSED, rules_version=old.rules_version,
                      intelligence_version=old.intelligence_version, steps=raw,
                      basis={**(old.basis or {}), "revised_from": version},
                      cross_department=len(_plan_departments(raw)) > 1, created_by_user_id=scope.user.id,
                      change_reason=reason)
    session.add(plan)
    await session.flush()
    await audit.record(session, action_code="repair_plan.revised", actor_user_id=scope.user.id,
                       detail={"incident": incident.reference, "from_version": version, "version": new_version,
                               "reason": reason})
    await _commit_or_conflict(session)
    return _plan_read(incident, plan)


def new_task_reference(now: datetime | None = None) -> str:
    return f"TSK-{(now or utcnow()).year}-" + "".join(secrets.choice(_ALPHABET) for _ in range(8))


async def _unused_task_reference(session: AsyncSession, taken: set[str]) -> str:
    for _ in range(8):
        ref = new_task_reference()
        if ref not in taken and await session.scalar(
                select(DepartmentTask.id).where(DepartmentTask.reference == ref)) is None:
            taken.add(ref)
            return ref
    raise ConflictError("Could not allocate a task reference. Try again.")


async def _record_complaint_status(session: AsyncSession, incident_id: uuid.UUID, to_status: str, note: str,
                                   actor_id: uuid.UUID) -> int:
    complaints = list(await session.scalars(
        select(Complaint).join(IncidentComplaint, IncidentComplaint.complaint_id == Complaint.id)
        .where(IncidentComplaint.incident_id == incident_id, IncidentComplaint.removed_at.is_(None))))
    for c in complaints:
        if c.status == to_status:
            continue
        session.add(ComplaintStatusHistory(complaint_id=c.id, from_status=c.status, to_status=to_status,
                                           actor_type="user", actor_user_id=actor_id, note=note))
        c.status = to_status
    await session.flush()
    return len(complaints)


async def approve_plan(session: AsyncSession, scope: StaffScope, reference: str, version: int, reason: str) -> PlanRead:
    if not _is_supervisor(scope):
        raise ForbiddenError("A supervisor of a department involved in the plan or an administrator is required.")
    incident = await get_incident(session, scope, reference, lock=True)
    _open_or_conflict(incident)
    plan = await _current_proposed(session, incident, version, lock=True)
    _require_plan_supervisor(scope, incident, plan.steps)
    latest = max(p.version for p in await _plans(session, incident.id))
    if plan.version != latest:
        raise ConflictError("A newer plan version exists. Review it before approving.")
    if await session.scalar(select(RepairPlan.id).where(RepairPlan.incident_id == incident.id,
                                                        RepairPlan.status == PLAN_APPROVED)):
        raise ConflictError("This incident already has an approved repair plan.")
    steps = dag.parse_steps(plan.steps)  # re-validated at approval time
    depts = await departments(session)
    now = utcnow()
    plan.status, plan.approved_by_user_id, plan.approved_at, plan.approval_reason = PLAN_APPROVED, scope.user.id, now, reason
    try:
        # The partial unique index (one approved plan per incident) and the (plan, step) unique key reject a
        # concurrent second approval; on PostgreSQL the plan row lock above already serializes it.
        return await _materialize(session, scope, incident, plan, steps, depts, reason, now)
    except IntegrityError:
        await session.rollback()
        raise ConflictError("This incident already has an approved repair plan.") from None


async def _materialize(session: AsyncSession, scope: StaffScope, incident: Incident, plan: RepairPlan,
                       steps: Sequence[dag.Step], depts: Departments, reason: str, now: datetime) -> PlanRead:
    await session.flush()
    taken: set[str] = set()
    by_key: dict[str, DepartmentTask] = {}
    for s in steps:
        dept_id = depts.by_code.get(s.department)
        if dept_id is None:
            raise AppValidationError(f"Unknown department {s.department}.")
        has_mandatory = any(d.kind == "mandatory" for d in s.depends_on)
        task = DepartmentTask(
            reference=await _unused_task_reference(session, taken), incident_id=incident.id, plan_id=plan.id,
            step_key=s.key, department_id=dept_id, title=s.title, description=s.description, task_type=s.task_type,
            priority_band=s.priority_band, mandatory=s.mandatory, safety=s.safety, conditional=s.conditional,
            requires_before=s.requires_before, requires_after=s.requires_after,
            status=BLOCKED if has_mandatory else PENDING, source_refs=[r.model_dump() for r in s.source_refs],
            created_at=now)
        session.add(task)
        by_key[s.key] = task
    await session.flush()
    for s in steps:
        task = by_key[s.key]
        session.add(TaskEvent(task_id=task.id, event_type="created", to_status=task.status, actor_user_id=scope.user.id,
                              reason=reason, detail={"plan_version": plan.version, "step_key": s.key}))
        for d in s.depends_on:
            session.add(TaskDependency(task_id=task.id, depends_on_task_id=by_key[d.key].id, kind=d.kind))
    session.add(IncidentEvent(incident_id=incident.id, event_type="plan_approved", actor_type="user",
                              actor_user_id=scope.user.id, reason=reason,
                              detail={"plan_version": plan.version, "tasks": len(steps),
                                      "departments": _plan_departments(plan.steps)}))
    await audit.record(session, action_code="repair_plan.approved", actor_user_id=scope.user.id,
                       detail={"incident": incident.reference, "version": plan.version, "reason": reason,
                               "cross_department": plan.cross_department, "tasks": [t.reference for t in by_key.values()]})
    await _record_complaint_status(session, incident.id, COMPLAINT_IN_REPAIR, NOTE_PLAN_APPROVED, scope.user.id)
    await _commit_or_conflict(session, "This incident already has an approved repair plan.")
    return _plan_read(incident, plan)


# ------------------------------------------------------------------ #
# Tasks: reads
# ------------------------------------------------------------------ #


def sla_for(task: DepartmentTask, now: datetime | None = None) -> SlaRead:
    s = get_settings()
    band = task.priority_band.upper()
    created = as_utc(task.created_at)
    response_due = created + timedelta(minutes=getattr(s, f"SLA_RESPONSE_MINUTES_{band}"))
    resolution_due = created + timedelta(hours=getattr(s, f"SLA_RESOLUTION_HOURS_{band}"))
    now = now or utcnow()
    responded = as_utc(task.acknowledged_at) or (as_utc(task.completed_at) if task.status in TERMINAL_STATUSES else None)
    resolved = as_utc(task.completed_at) if task.status in TERMINAL_STATUSES else None
    return SlaRead(response_due_at=response_due, resolution_due_at=resolution_due,
                   response_overdue=(responded or now) > response_due,
                   resolution_overdue=(resolved or now) > resolution_due)


async def _names(session: AsyncSession, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    rows = (await session.execute(select(User.id, User.display_name).where(User.id.in_(wanted)))).all()
    return {i: n for i, n in rows}


def _summary(task: DepartmentTask, incident_ref: str, depts: Departments, scope: StaffScope,
             names: dict[uuid.UUID, str]) -> dict[str, Any]:
    return dict(reference=task.reference, incident_reference=incident_ref, department=depts.code_of[task.department_id],
                department_name=depts.name_of[task.department_id], title=task.title, task_type=task.task_type,
                priority_band=task.priority_band, mandatory=task.mandatory, safety=task.safety,
                conditional=task.conditional, status=task.status,
                assigned_to_me=task.assigned_to_user_id == scope.user.id,
                assignee_name=names.get(task.assigned_to_user_id) if task.assigned_to_user_id else None,
                created_at=task.created_at, updated_at=task.updated_at,
                sla=None if task.status in TERMINAL_STATUSES else sla_for(task))


async def list_tasks(session: AsyncSession, scope: StaffScope, *, status: str | None, incident: str | None,
                     mine: bool, page: int, page_size: int) -> tuple[list[TaskSummary], int]:
    depts = await departments(session)
    conditions: list[Any] = []
    if not scope.is_admin:
        conditions.append(DepartmentTask.department_id == depts.by_code.get(scope.department_code))
    if status == "open":
        conditions.append(DepartmentTask.status.not_in(TERMINAL_STATUSES))
    elif status:
        conditions.append(DepartmentTask.status == status)
    if mine:
        conditions.append(DepartmentTask.assigned_to_user_id == scope.user.id)
    query = select(DepartmentTask, Incident.reference).join(Incident, Incident.id == DepartmentTask.incident_id)
    if incident:
        conditions.append(Incident.reference == incident.strip().upper())
    total = int(await session.scalar(select(func.count()).select_from(DepartmentTask)
                                     .join(Incident, Incident.id == DepartmentTask.incident_id).where(*conditions)) or 0)
    band = {"critical": 0, "high": 1, "moderate": 2, "low": 3}
    rows = (await session.execute(query.where(*conditions).order_by(DepartmentTask.created_at.desc(), DepartmentTask.id)
                                  .offset((page - 1) * page_size).limit(page_size))).all()
    names = await _names(session, (t.assigned_to_user_id for t, _ in rows))
    items = [TaskSummary(**_summary(t, ref, depts, scope, names)) for t, ref in rows]
    items.sort(key=lambda i: (i.status in TERMINAL_STATUSES, band.get(i.priority_band, 4)))
    return items, total


async def _get_task(session: AsyncSession, scope: StaffScope, reference: str, *, lock: bool = False
                    ) -> tuple[DepartmentTask, Incident, Departments]:
    query = select(DepartmentTask).where(DepartmentTask.reference == (reference or "").strip().upper()[:20])
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    task = await session.scalar(query)
    if task is None:
        raise NotFoundError("Task not found.")
    incident = await session.get(Incident, task.incident_id)
    depts = await departments(session)
    if incident is None or not can_view(scope, depts.code_of[task.department_id], incident):
        raise NotFoundError("Task not found.")
    return task, incident, depts


async def _links(session: AsyncSession, task: DepartmentTask, depts: Departments
                 ) -> tuple[list[TaskLink], list[TaskLink]]:
    pre = (await session.execute(select(TaskDependency, DepartmentTask).join(
        DepartmentTask, DepartmentTask.id == TaskDependency.depends_on_task_id).where(
        TaskDependency.task_id == task.id).order_by(DepartmentTask.reference))).all()
    post = (await session.execute(select(TaskDependency, DepartmentTask).join(
        DepartmentTask, DepartmentTask.id == TaskDependency.task_id).where(
        TaskDependency.depends_on_task_id == task.id).order_by(DepartmentTask.reference))).all()

    def link(d: TaskDependency, t: DepartmentTask, satisfied: bool) -> TaskLink:
        return TaskLink(reference=t.reference, title=t.title, department=depts.code_of[t.department_id],
                        status=t.status, kind=d.kind, satisfied=satisfied)

    return ([link(d, t, dag.prerequisite_satisfied(t.status, t.cancellation_kind)) for d, t in pre],
            [link(d, t, dag.prerequisite_satisfied(task.status, task.cancellation_kind)) for d, t in post])


def _blocked_by(prereqs: Sequence[TaskLink]) -> list[str]:
    return [f"{p.reference} ({p.title}) is {p.status.replace('_', ' ')}" for p in prereqs
            if p.kind == "mandatory" and not p.satisfied]


def _allowed(task: DepartmentTask, dept: str, scope: StaffScope, blocked: bool) -> list[str]:
    actions: list[str] = []
    if task.status in TERMINAL_STATUSES:
        return actions
    if can_act(scope, dept):
        if task.status in TRANSITIONS["acknowledge"]:
            actions.append("acknowledge")
        if task.status in TRANSITIONS["start"] and not blocked:
            actions.append("start")
        if task.status in TRANSITIONS["submit"]:
            actions.append("submit")
        actions.append("add_evidence")
    if can_manage(scope, dept):
        actions.append("assign")
        if task.status == AWAITING_VERIFICATION and (scope.is_admin or task.submitted_by_user_id != scope.user.id):
            actions += ["verify", "reject"]
        actions += ["cancel", "evidence_exception"]
    return actions


async def task_detail(session: AsyncSession, scope: StaffScope, reference: str) -> TaskDetail:
    task, incident, depts = await _get_task(session, scope, reference)
    dept = depts.code_of[task.department_id]
    prereqs, dependents = await _links(session, task, depts)
    blocked = _blocked_by(prereqs)
    evidence = list(await session.scalars(select(TaskEvidence).where(TaskEvidence.task_id == task.id)
                                          .order_by(TaskEvidence.created_at)))
    events = list(await session.scalars(select(TaskEvent).where(TaskEvent.task_id == task.id)
                                        .order_by(TaskEvent.created_at, TaskEvent.id)))
    names = await _names(session, [task.assigned_to_user_id, *(e.actor_user_id for e in events)])
    hashes = [e.perceptual_hash for e in evidence if e.perceptual_hash]
    return TaskDetail(
        **_summary(task, incident.reference, depts, scope, names), description=task.description,
        requires_before=task.requires_before, requires_after=task.requires_after,
        evidence_exception_reason=task.evidence_exception_reason, cancellation_kind=task.cancellation_kind,
        status_reason=task.status_reason, work_notes=task.work_notes, source_refs=task.source_refs or [],
        prerequisites=prereqs, dependents=dependents, blocked_by=blocked,
        evidence=[EvidenceItem(id=e.id, phase=e.phase, content_type=e.content_type, size_bytes=e.size_bytes,
                               latitude=e.latitude, longitude=e.longitude, gps_accuracy_m=e.gps_accuracy_m,
                               captured_at=e.captured_at, notes=e.notes, from_complaint=e.source_evidence_id is not None,
                               possible_duplicate=bool(e.perceptual_hash) and hashes.count(e.perceptual_hash) > 1,
                               created_at=e.created_at) for e in evidence],
        events=[TaskEventRead(event_type=e.event_type, from_status=e.from_status, to_status=e.to_status,
                              actor_name=names.get(e.actor_user_id) if e.actor_user_id else "System", reason=e.reason,
                              created_at=e.created_at) for e in events],
        permissions=TaskPermissions(can_act=can_act(scope, dept), can_manage=can_manage(scope, dept),
                                    allowed_actions=_allowed(task, dept, scope, bool(blocked))),
        assigned_at=task.assigned_at, acknowledged_at=task.acknowledged_at, started_at=task.started_at,
        submitted_at=task.submitted_at, completed_at=task.completed_at,
    )


async def assignees(session: AsyncSession, scope: StaffScope, department: str | None) -> list[Assignee]:
    code = department or scope.department_code
    if code is None or not can_manage(scope, code):
        raise ForbiddenError("A supervisor of this department or an administrator is required.")
    dept_id = (await departments(session)).by_code.get(code)
    rows = await session.scalars(select(User).where(User.department_id == dept_id, User.is_active.is_(True),
                                                    User.role.in_(("official", "supervisor")))
                                 .order_by(User.display_name))
    return [Assignee(id=u.id, name=u.display_name, role=u.role) for u in rows]


# ------------------------------------------------------------------ #
# Tasks: transitions
# ------------------------------------------------------------------ #


def _event(task: DepartmentTask, event_type: str, actor: uuid.UUID | None, *, frm: str | None = None,
           to: str | None = None, reason: str | None = None, detail: dict[str, Any] | None = None) -> TaskEvent:
    return TaskEvent(task_id=task.id, event_type=event_type, from_status=frm, to_status=to, actor_user_id=actor,
                     reason=reason, detail=detail or {})


async def _unmet_mandatory(session: AsyncSession, task: DepartmentTask) -> list[DepartmentTask]:
    rows = list(await session.scalars(select(DepartmentTask).join(
        TaskDependency, TaskDependency.depends_on_task_id == DepartmentTask.id).where(
        TaskDependency.task_id == task.id, TaskDependency.kind == "mandatory")))
    return [t for t in rows if not dag.prerequisite_satisfied(t.status, t.cancellation_kind)]


async def _release_dependents(session: AsyncSession, task: DepartmentTask, actor: uuid.UUID) -> list[str]:
    """Blocked dependents whose mandatory prerequisites are now all satisfied become pending or assigned."""
    dependents = list(await session.scalars(
        select(DepartmentTask).join(TaskDependency, TaskDependency.task_id == DepartmentTask.id)
        .where(TaskDependency.depends_on_task_id == task.id, DepartmentTask.status == BLOCKED)
        .order_by(DepartmentTask.id).with_for_update().execution_options(populate_existing=True)))
    released: list[str] = []
    for dep in dependents:
        if await _unmet_mandatory(session, dep):
            continue
        target = ASSIGNED if dep.assigned_to_user_id else PENDING
        session.add(_event(dep, "unblocked", actor, frm=BLOCKED, to=target,
                           detail={"prerequisite": task.reference}))
        dep.status = target
        released.append(dep.reference)
    return released


async def _has_evidence(session: AsyncSession, task: DepartmentTask, phase: str) -> bool:
    return bool(await session.scalar(select(func.count()).select_from(TaskEvidence).where(
        TaskEvidence.task_id == task.id, TaskEvidence.phase == phase)))


async def transition(session: AsyncSession, scope: StaffScope, reference: str, action: str, *,
                     note: str | None = None, reason: str | None = None) -> TaskDetail:
    task, incident, depts = await _get_task(session, scope, reference, lock=True)
    dept = depts.code_of[task.department_id]
    allowed = can_manage(scope, dept) if action in MANAGE_ACTIONS else can_act(scope, dept)
    if not allowed:
        raise ForbiddenError("This action needs " + ("a supervisor of the owning department or an administrator."
                                                     if action in MANAGE_ACTIONS else "staff of the owning department."))
    if incident.status != INCIDENT_OPEN:
        raise ConflictError(f"The incident is {incident.status}.")
    if task.status not in TRANSITIONS[action]:
        raise ConflictError(f"Cannot {action} a task that is {task.status.replace('_', ' ')}.",
                            detail={"status": task.status})
    now = utcnow()
    if action == "start":
        unmet = await _unmet_mandatory(session, task)
        if unmet:
            raise ConflictError("Mandatory prerequisites are not satisfied.",
                                detail={"blocked_by": [t.reference for t in unmet]})
        task.started_at = task.started_at or now
    elif action == "acknowledge":
        task.acknowledged_at = now
        if task.assigned_to_user_id is None:
            task.assigned_to_user_id, task.assigned_at = scope.user.id, now
    elif action == "submit":
        missing = [p for p, needed in (("before", task.requires_before), ("after", task.requires_after))
                   if needed and not await _has_evidence(session, task, p)]
        if missing and not task.evidence_exception_reason:
            raise ConflictError("Required repair evidence is missing.", detail={"missing_phases": missing})
        task.submitted_at, task.submitted_by_user_id = now, scope.user.id
        if note:
            task.work_notes = note
    elif action in ("verify", "reject"):
        if task.submitted_by_user_id == scope.user.id and not scope.is_admin:
            raise ForbiddenError("A different supervisor must verify work you submitted.")
        task.verified_by_user_id = scope.user.id if action == "verify" else None
        task.status_reason = reason
        if action == "verify":
            task.completed_at = now
    frm, task.status = task.status, ACTION_TARGET[action]
    session.add(_event(task, ACTION_EVENT[action], scope.user.id, frm=frm, to=task.status, reason=reason or note))
    released = await _release_dependents(session, task, scope.user.id) if action == "verify" else []
    await audit.record(session, action_code=f"task.{ACTION_EVENT[action]}", actor_user_id=scope.user.id,
                       detail={"task": task.reference, "incident": incident.reference, "from": frm, "to": task.status,
                               "reason": reason, "released": released})
    await _commit_or_conflict(session)
    return await task_detail(session, scope, reference)


async def assign(session: AsyncSession, scope: StaffScope, reference: str, assignee_id: uuid.UUID,
                 reason: str | None) -> TaskDetail:
    task, incident, depts = await _get_task(session, scope, reference, lock=True)
    dept = depts.code_of[task.department_id]
    if not can_manage(scope, dept):
        raise ForbiddenError("A supervisor of the owning department or an administrator is required.")
    if task.status not in (PENDING, ASSIGNED, BLOCKED):
        raise ConflictError(f"Cannot reassign a task that is {task.status.replace('_', ' ')}.")
    user = await session.get(User, assignee_id)
    if (user is None or not user.is_active or user.role not in ("official", "supervisor")
            or user.department_id != task.department_id):
        raise AppValidationError("The assignee must be active staff of the owning department.")
    frm = task.status
    task.assigned_to_user_id, task.assigned_at = user.id, utcnow()
    if task.status == PENDING:
        task.status = ASSIGNED
    session.add(_event(task, "assigned", scope.user.id, frm=frm, to=task.status, reason=reason,
                       detail={"assignee": user.display_name}))
    await audit.record(session, action_code="task.assigned", actor_user_id=scope.user.id, target_user_id=user.id,
                       detail={"task": task.reference, "incident": incident.reference, "reason": reason})
    await _commit_or_conflict(session)
    return await task_detail(session, scope, reference)


async def cancel(session: AsyncSession, scope: StaffScope, reference: str, kind: str, reason: str) -> TaskDetail:
    task, incident, depts = await _get_task(session, scope, reference, lock=True)
    if not can_manage(scope, depts.code_of[task.department_id]):
        raise ForbiddenError("A supervisor of the owning department or an administrator is required.")
    if incident.status != INCIDENT_OPEN:
        raise ConflictError(f"The incident is {incident.status}.")
    if task.status in TERMINAL_STATUSES:
        raise ConflictError(f"The task is already {task.status}.")
    frm = task.status
    task.status, task.cancellation_kind, task.status_reason = CANCELLED, kind, reason
    task.completed_at = utcnow()
    session.add(_event(task, "cancelled", scope.user.id, frm=frm, to=CANCELLED, reason=reason, detail={"kind": kind}))
    released = await _release_dependents(session, task, scope.user.id) if kind == CANCEL_NOT_REQUIRED else []
    await audit.record(session, action_code="task.cancelled", actor_user_id=scope.user.id,
                       detail={"task": task.reference, "incident": incident.reference, "kind": kind,
                               "mandatory": task.mandatory, "reason": reason, "released": released})
    await _commit_or_conflict(session)
    return await task_detail(session, scope, reference)


async def evidence_exception(session: AsyncSession, scope: StaffScope, reference: str, reason: str) -> TaskDetail:
    task, incident, depts = await _get_task(session, scope, reference, lock=True)
    if not can_manage(scope, depts.code_of[task.department_id]):
        raise ForbiddenError("A supervisor of the owning department or an administrator is required.")
    if task.status in TERMINAL_STATUSES:
        raise ConflictError(f"The task is already {task.status}.")
    task.evidence_exception_reason, task.evidence_exception_by_user_id = reason, scope.user.id
    session.add(_event(task, "evidence_exception", scope.user.id, reason=reason))
    await audit.record(session, action_code="task.evidence_exception", actor_user_id=scope.user.id,
                       detail={"task": task.reference, "incident": incident.reference, "reason": reason})
    await _commit_or_conflict(session)
    return await task_detail(session, scope, reference)


# ------------------------------------------------------------------ #
# Repair evidence
# ------------------------------------------------------------------ #


def _check_coords(lat: float | None, lon: float | None, acc: float | None) -> None:
    if (lat is None) != (lon is None):
        raise AppValidationError("Latitude and longitude must be given together.")
    if lat is not None and not (-90 <= lat <= 90 and -180 <= lon <= 180):  # type: ignore[operator]
        raise AppValidationError("Coordinates are out of range.")
    if acc is not None and not (0 <= acc <= 10_000):
        raise AppValidationError("GPS accuracy is out of range.")


async def add_evidence(session: AsyncSession, store: Any, scope: StaffScope, reference: str, *, phase: str,
                       photo: bytes | None, source_evidence_id: uuid.UUID | None, latitude: float | None,
                       longitude: float | None, accuracy: float | None, captured_at: datetime | None,
                       notes: str | None) -> TaskDetail:
    task, incident, depts = await _get_task(session, scope, reference, lock=True)
    if not can_act(scope, depts.code_of[task.department_id]):
        raise ForbiddenError("Only staff of the owning department can add repair evidence.")
    if task.status in TERMINAL_STATUSES or incident.status != INCIDENT_OPEN:
        raise ConflictError("Evidence can no longer be added to this task.")
    if phase not in ("before", "during", "after"):
        raise AppValidationError("Unknown evidence phase.")
    _check_coords(latitude, longitude, accuracy)
    if captured_at is not None and as_utc(captured_at) > utcnow() + timedelta(minutes=5):
        raise AppValidationError("The capture time is in the future.")
    row = TaskEvidence(task_id=task.id, phase=phase, latitude=latitude, longitude=longitude, gps_accuracy_m=accuracy,
                       captured_at=captured_at, notes=(notes or "").strip()[:1000] or None,
                       uploaded_by_user_id=scope.user.id)
    if (photo is None) == (source_evidence_id is None):
        raise AppValidationError("Provide either a photo or an existing complaint evidence id.")
    path = None
    if source_evidence_id is not None:
        if phase != "before":
            raise AppValidationError("Existing complaint evidence can only be used as before evidence.")
        ev = await session.scalar(select(Evidence).join(
            IncidentComplaint, IncidentComplaint.complaint_id == Evidence.complaint_id).where(
            Evidence.id == source_evidence_id, Evidence.kind == "photo", IncidentComplaint.incident_id == incident.id,
            IncidentComplaint.removed_at.is_(None)))
        if ev is None:
            raise NotFoundError("Evidence not found in this incident.")
        row.source_evidence_id, row.content_type, row.sha256, row.perceptual_hash = ev.id, ev.content_type, ev.sha256, \
            ev.perceptual_hash
    else:
        info = validate_photo(photo or b"")
        path = f"tasks/{task.id}/{uuid.uuid4().hex}.{info.extension}"
        row.storage_path, row.content_type, row.size_bytes, row.sha256 = path, info.content_type, info.size_bytes, \
            info.sha256
        row.perceptual_hash, row.width, row.height = info.perceptual_hash, info.width, info.height
        await store.upload(path, photo, info.content_type)
    session.add(row)
    session.add(_event(task, "evidence_added", scope.user.id, detail={"phase": phase,
                                                                     "from_complaint": source_evidence_id is not None}))
    try:
        await audit.record(session, action_code="task.evidence_added", actor_user_id=scope.user.id,
                           detail={"task": task.reference, "phase": phase})
        await session.commit()
    except Exception:
        await session.rollback()
        if path:
            try:
                await store.delete([path])
            except Exception:  # noqa: BLE001 - best effort cleanup of an orphaned object
                pass
        raise
    return await task_detail(session, scope, reference)


async def evidence_url(session: AsyncSession, store: Any, scope: StaffScope, reference: str,
                       evidence_id: uuid.UUID) -> tuple[str, int]:
    task, _, _ = await _get_task(session, scope, reference)
    row = await session.scalar(select(TaskEvidence).where(TaskEvidence.id == evidence_id,
                                                          TaskEvidence.task_id == task.id))
    if row is None:
        raise NotFoundError("Evidence not found.")
    path = row.storage_path
    if path is None:
        path = await session.scalar(select(Evidence.storage_path).where(Evidence.id == row.source_evidence_id))
        if path is None:
            raise NotFoundError("Evidence not found.")
    ttl = get_settings().SIGNED_URL_TTL_SECONDS
    return await store.signed_url(path, ttl), ttl


# ------------------------------------------------------------------ #
# Repair graph
# ------------------------------------------------------------------ #


async def _approved_plan(session: AsyncSession, incident_id: uuid.UUID) -> RepairPlan | None:
    return await session.scalar(select(RepairPlan).where(RepairPlan.incident_id == incident_id,
                                                         RepairPlan.status == PLAN_APPROVED))


async def _plan_tasks(session: AsyncSession, plan: RepairPlan) -> tuple[list[DepartmentTask], list[TaskDependency]]:
    tasks = list(await session.scalars(select(DepartmentTask).where(DepartmentTask.plan_id == plan.id)
                                       .order_by(DepartmentTask.created_at, DepartmentTask.reference)))
    ids = [t.id for t in tasks]
    deps = list(await session.scalars(select(TaskDependency).where(TaskDependency.task_id.in_(ids)))) if ids else []
    return tasks, deps


async def repair_graph(session: AsyncSession, scope: StaffScope, reference: str) -> RepairGraph:
    incident = await _incident_for_plans(session, scope, reference)
    plan = await _approved_plan(session, incident.id)
    if plan is None:
        return RepairGraph(incident_reference=incident.reference, plan_version=None, tasks=[], dependencies=[])
    tasks, deps = await _plan_tasks(session, plan)
    depts = await departments(session)
    by_id = {t.id: t for t in tasks}
    st = dag.edge_stages([str(t.id) for t in tasks], [(str(d.depends_on_task_id), str(d.task_id)) for d in deps])
    out_tasks = []
    for t in tasks:
        unmet = [by_id[d.depends_on_task_id].reference for d in deps if d.task_id == t.id and d.kind == "mandatory"
                 and not dag.prerequisite_satisfied(by_id[d.depends_on_task_id].status,
                                                    by_id[d.depends_on_task_id].cancellation_kind)]
        out_tasks.append(GraphTask(reference=t.reference, step_key=t.step_key, title=t.title,
                                   department=depts.code_of[t.department_id], task_type=t.task_type, status=t.status,
                                   mandatory=t.mandatory, safety=t.safety, conditional=t.conditional,
                                   stage=st[str(t.id)], blocked_by=unmet))
    return RepairGraph(
        incident_reference=incident.reference, plan_version=plan.version, tasks=out_tasks,
        dependencies=[GraphDependency(source=by_id[d.depends_on_task_id].reference, target=by_id[d.task_id].reference,
                                      kind=d.kind, satisfied=dag.prerequisite_satisfied(
                                          by_id[d.depends_on_task_id].status,
                                          by_id[d.depends_on_task_id].cancellation_kind)) for d in deps])


# ------------------------------------------------------------------ #
# Closure gate
# ------------------------------------------------------------------ #


async def _gates(session: AsyncSession, incident: Incident) -> tuple[list[Gate], list[str]]:
    gates: list[Gate] = [Gate(code="incident_open", passed=incident.status == INCIDENT_OPEN,
                              message=f"Incident is {incident.status}.")]
    plan = await _approved_plan(session, incident.id)
    gates.append(Gate(code="approved_plan", passed=plan is not None,
                      message="An approved repair plan exists." if plan else "No repair plan has been approved."))
    if plan is None:
        return gates, []
    tasks, _ = await _plan_tasks(session, plan)
    unfinished = [t.reference for t in tasks if t.status not in TERMINAL_STATUSES]
    gates.append(Gate(code="all_tasks_finished", passed=not unfinished, tasks=unfinished,
                      message="Every task is completed or cancelled." if not unfinished
                      else "Some tasks are still open."))
    unmet = [t.reference for t in tasks if t.mandatory and not dag.prerequisite_satisfied(t.status,
                                                                                         t.cancellation_kind)]
    gates.append(Gate(code="mandatory_tasks_satisfied", passed=not unmet, tasks=unmet,
                      message="Every mandatory task is completed or cancelled as not required by a supervisor."
                      if not unmet else "Mandatory tasks are not completed (cancelling as invalid does not count)."))
    missing: list[str] = []
    for t in tasks:
        if t.status != COMPLETED or t.evidence_exception_reason:
            continue
        for phase, needed in (("before", t.requires_before), ("after", t.requires_after)):
            if needed and not await _has_evidence(session, t, phase):
                missing.append(f"{t.reference}:{phase}")
    gates.append(Gate(code="required_evidence", passed=not missing, tasks=missing,
                      message="Required repair evidence exists or has an approved exception." if not missing
                      else "Required repair evidence is missing."))
    unverified = [t.reference for t in tasks if t.status == COMPLETED and t.verified_by_user_id is None]
    gates.append(Gate(code="verification", passed=not unverified, tasks=unverified,
                      message="Every completed task was verified by an authorized supervisor." if not unverified
                      else "Some completed tasks have no recorded verifier."))
    cancelled_mandatory = [t.reference for t in tasks if t.mandatory and t.status == CANCELLED]
    return gates, cancelled_mandatory


async def closure_check(session: AsyncSession, scope: StaffScope, reference: str) -> ClosureCheck:
    incident = await get_incident(session, scope, reference)
    gates, cancelled = await _gates(session, incident)
    return ClosureCheck(incident_reference=incident.reference, status=incident.status,
                        can_close=all(g.passed for g in gates), gates=gates, cancelled_mandatory=cancelled,
                        can_approve_closure=_supervisor_of(scope, incident.domains or []))


async def close_incident(session: AsyncSession, scope: StaffScope, reference: str, reason: str) -> ClosureResult:
    incident = await get_incident(session, scope, reference, lock=True)
    if not _supervisor_of(scope, incident.domains or []):
        raise ForbiddenError("A supervisor of an involved department or an administrator is required.")
    gates, cancelled = await _gates(session, incident)
    failed = [g for g in gates if not g.passed]
    if failed:
        raise ConflictError("The incident cannot be closed yet.",
                            detail={"gates": [g.model_dump() for g in failed]})
    now = utcnow()
    incident.status, incident.closed_at, incident.closed_by_user_id, incident.closure_reason = \
        INCIDENT_CLOSED, now, scope.user.id, reason
    session.add(IncidentEvent(incident_id=incident.id, event_type="closed", actor_type="user",
                              actor_user_id=scope.user.id, reason=reason,
                              detail={"cancelled_mandatory": cancelled}))
    count = await _record_complaint_status(session, incident.id, COMPLAINT_RESOLVED, NOTE_RESOLVED, scope.user.id)
    await audit.record(session, action_code="incident.closed", actor_user_id=scope.user.id,
                       detail={"incident": incident.reference, "reason": reason, "cancelled_mandatory": cancelled,
                               "complaints": count})
    await _commit_or_conflict(session)
    return ClosureResult(incident_reference=incident.reference, status=incident.status, closed_at=now,
                         cancelled_mandatory=cancelled, complaints_updated=count)


async def set_public_notice(session: AsyncSession, scope: StaffScope, reference: str, notice: str | None,
                            reason: str) -> NoticeResult:
    incident = await get_incident(session, scope, reference, lock=True)
    if not _supervisor_of(scope, incident.domains or []):
        raise ForbiddenError("A supervisor of an involved department or an administrator is required.")
    if incident.status not in (INCIDENT_OPEN, INCIDENT_CLOSED):
        raise ConflictError(f"The incident is {incident.status}.")
    now = utcnow()
    incident.public_notice, incident.public_notice_updated_at = notice, now
    session.add(IncidentEvent(incident_id=incident.id, event_type="public_notice", actor_type="user",
                              actor_user_id=scope.user.id, reason=reason, detail={"cleared": notice is None}))
    await audit.record(session, action_code="incident.public_notice", actor_user_id=scope.user.id,
                       detail={"incident": incident.reference, "reason": reason, "notice": notice})
    await _commit_or_conflict(session)
    return NoticeResult(incident_reference=incident.reference, public_notice=notice, updated_at=now)


__all__ = ["approve_plan", "assign", "cancel", "close_incident", "closure_check", "evidence_exception", "list_plans",
           "list_tasks", "propose_plan", "repair_graph", "revise_plan", "set_public_notice", "task_detail",
           "transition"]
