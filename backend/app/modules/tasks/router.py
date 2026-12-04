"""Department tasks, repair plans, repair evidence and closure endpoints (Specs 08 and 09).

Staff only. Citizens get 403 and guests or anonymous callers 401 through the
shared `get_scope` dependency. Static routes are registered before dynamic ones.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.complaints.media import PHOTO_MAX_BYTES, EvidenceRejectedError
from app.modules.complaints.schemas import SignedUrl
from app.modules.complaints.storage import EvidenceStore, get_evidence_store
from app.modules.incidents.router import get_scope
from app.modules.incidents.schemas import ReasonBody
from app.modules.incidents.service import StaffScope
from app.modules.tasks import service
from app.modules.tasks.schemas import (
    Assignee, AssignBody, CancelBody, ClosureCheck, ClosureResult, NoticeBody, NoticeResult, OptionalNote, PlanList,
    PlanRead, PlanStepsBody, ProposeBody, RepairGraph, TaskDetail, TaskList,
)

tasks_router = APIRouter(prefix="/api/v1/tasks", tags=["tasks"])
repair_router = APIRouter(prefix="/api/v1/incidents", tags=["repair"])

TaskStatusFilter = Literal["open", "pending", "assigned", "blocked", "acknowledged", "in_progress",
                           "awaiting_verification", "completed", "rejected", "cancelled"]


@tasks_router.get("", response_model=TaskList)
async def list_tasks(status: TaskStatusFilter | None = Query("open"), incident: str | None = Query(None, max_length=20),
                     mine: bool = False, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=50),
                     scope: StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db)) -> TaskList:
    items, total = await service.list_tasks(db, scope, status=status, incident=incident, mine=mine, page=page,
                                            page_size=page_size)
    return TaskList(items=items, total=total, page=page, page_size=page_size, scope=scope.label)


@tasks_router.get("/assignees", response_model=list[Assignee])
async def list_assignees(department: str | None = Query(None, max_length=32), scope: StaffScope = Depends(get_scope),
                         db: AsyncSession = Depends(get_db)) -> list[Assignee]:
    return await service.assignees(db, scope, department)


@tasks_router.get("/{reference}", response_model=TaskDetail)
async def task_detail(reference: str, scope: StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db)):
    return await service.task_detail(db, scope, reference)


@tasks_router.post("/{reference}/assign", response_model=TaskDetail)
async def assign(reference: str, body: AssignBody, scope: StaffScope = Depends(get_scope),
                 db: AsyncSession = Depends(get_db)):
    return await service.assign(db, scope, reference, body.assignee_id, (body.reason or "").strip() or None)


@tasks_router.post("/{reference}/acknowledge", response_model=TaskDetail)
async def acknowledge(reference: str, body: OptionalNote | None = None, scope: StaffScope = Depends(get_scope),
                      db: AsyncSession = Depends(get_db)):
    return await service.transition(db, scope, reference, "acknowledge", note=body.note if body else None)


@tasks_router.post("/{reference}/start", response_model=TaskDetail)
async def start(reference: str, body: OptionalNote | None = None, scope: StaffScope = Depends(get_scope),
                db: AsyncSession = Depends(get_db)):
    return await service.transition(db, scope, reference, "start", note=body.note if body else None)


@tasks_router.post("/{reference}/submit", response_model=TaskDetail)
async def submit(reference: str, body: OptionalNote | None = None, scope: StaffScope = Depends(get_scope),
                 db: AsyncSession = Depends(get_db)):
    """Submit for verification. Required before/after evidence must exist unless an exception was approved."""
    return await service.transition(db, scope, reference, "submit", note=body.note if body else None)


@tasks_router.post("/{reference}/verify", response_model=TaskDetail)
async def verify(reference: str, body: ReasonBody, scope: StaffScope = Depends(get_scope),
                 db: AsyncSession = Depends(get_db)):
    return await service.transition(db, scope, reference, "verify", reason=body.reason)


@tasks_router.post("/{reference}/reject", response_model=TaskDetail)
async def reject(reference: str, body: ReasonBody, scope: StaffScope = Depends(get_scope),
                 db: AsyncSession = Depends(get_db)):
    return await service.transition(db, scope, reference, "reject", reason=body.reason)


@tasks_router.post("/{reference}/cancel", response_model=TaskDetail)
async def cancel(reference: str, body: CancelBody, scope: StaffScope = Depends(get_scope),
                 db: AsyncSession = Depends(get_db)):
    return await service.cancel(db, scope, reference, body.kind, body.reason)


@tasks_router.post("/{reference}/evidence-exception", response_model=TaskDetail)
async def evidence_exception(reference: str, body: ReasonBody, scope: StaffScope = Depends(get_scope),
                             db: AsyncSession = Depends(get_db)):
    return await service.evidence_exception(db, scope, reference, body.reason)


@tasks_router.post("/{reference}/evidence", response_model=TaskDetail)
async def add_evidence(
    reference: str,
    phase: Literal["before", "during", "after"] = Form(...),
    latitude: float | None = Form(None), longitude: float | None = Form(None), accuracy: float | None = Form(None),
    captured_at: datetime | None = Form(None), notes: str | None = Form(None, max_length=1000),
    source_evidence_id: uuid.UUID | None = Form(None), photo: UploadFile | None = File(None),
    scope: StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db),
    store: EvidenceStore = Depends(get_evidence_store),
):
    data = None
    if photo is not None:
        data = await photo.read(PHOTO_MAX_BYTES + 1)
        if len(data) > PHOTO_MAX_BYTES:
            raise EvidenceRejectedError("photo", "too_large")
    return await service.add_evidence(db, store, scope, reference, phase=phase, photo=data,
                                      source_evidence_id=source_evidence_id, latitude=latitude, longitude=longitude,
                                      accuracy=accuracy, captured_at=captured_at, notes=notes)


@tasks_router.get("/{reference}/evidence/{evidence_id}/url", response_model=SignedUrl)
async def evidence_url(reference: str, evidence_id: uuid.UUID, scope: StaffScope = Depends(get_scope),
                       db: AsyncSession = Depends(get_db), store: EvidenceStore = Depends(get_evidence_store)):
    url, ttl = await service.evidence_url(db, store, scope, reference, evidence_id)
    return SignedUrl(url=url, expires_in=ttl)


# ------------------------------------------------------------------ #
# Incident-scoped repair endpoints
# ------------------------------------------------------------------ #


@repair_router.get("/{reference}/repair-plans", response_model=PlanList)
async def list_plans(reference: str, scope: StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db)):
    return await service.list_plans(db, scope, reference)


@repair_router.post("/{reference}/repair-plans", response_model=PlanRead, status_code=201)
async def propose_plan(reference: str, body: ProposeBody | None = None, scope: StaffScope = Depends(get_scope),
                       db: AsyncSession = Depends(get_db)):
    """Deterministic proposal. It authorizes nothing until approved. Supervisors may correct the departments."""
    departments = body.departments if body else None
    return await service.propose_plan(db, scope, reference, departments=departments,
                                      reason=(body.reason or "").strip() or None if body else None)


@repair_router.put("/{reference}/repair-plans/{version}", response_model=PlanRead)
async def revise_plan(reference: str, version: int, body: PlanStepsBody, scope: StaffScope = Depends(get_scope),
                      db: AsyncSession = Depends(get_db)):
    return await service.revise_plan(db, scope, reference, version, body.steps, body.reason)


@repair_router.post("/{reference}/repair-plans/{version}/approve", response_model=PlanRead)
async def approve_plan(reference: str, version: int, body: ReasonBody, scope: StaffScope = Depends(get_scope),
                       db: AsyncSession = Depends(get_db)):
    return await service.approve_plan(db, scope, reference, version, body.reason)


@repair_router.get("/{reference}/repair-graph", response_model=RepairGraph)
async def repair_graph(reference: str, scope: StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db)):
    return await service.repair_graph(db, scope, reference)


@repair_router.get("/{reference}/closure-check", response_model=ClosureCheck)
async def closure_check(reference: str, scope: StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db)):
    return await service.closure_check(db, scope, reference)


@repair_router.post("/{reference}/close", response_model=ClosureResult)
async def close_incident(reference: str, body: ReasonBody, scope: StaffScope = Depends(get_scope),
                         db: AsyncSession = Depends(get_db)):
    return await service.close_incident(db, scope, reference, body.reason)


@repair_router.put("/{reference}/public-notice", response_model=NoticeResult)
async def public_notice(reference: str, body: NoticeBody, scope: StaffScope = Depends(get_scope),
                        db: AsyncSession = Depends(get_db)):
    return await service.set_public_notice(db, scope, reference, body.notice, body.reason)
