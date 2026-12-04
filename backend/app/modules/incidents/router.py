"""Staff incident and correlation endpoints (Spec 05, Requirements 4 and 6).

Routers validate input and resolve the caller's scope; `service` enforces role,
department scope and workflow rules. Out-of-scope resources return 404.
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.auth.dependencies import CurrentUser, require_roles
from app.modules.departments.models import DEPARTMENT_SEED
from app.modules.incidents import service
from app.modules.incidents.schemas import (
    CandidateList,
    CandidateRead,
    DecisionResult,
    IncidentDetail,
    IncidentHistory,
    IncidentList,
    MemberRead,
    MergeBody,
    MergeResult,
    ReasonBody,
    ReprocessResponse,
    SplitBody,
    SplitResult,
    StaffOverview,
)

Domain = Literal[tuple(code for _, code, _ in DEPARTMENT_SEED)]  # type: ignore[valid-type]
CandidateStatus = Literal["proposed", "auto_approved", "approved", "rejected", "not_eligible"]

staff_only = require_roles(*service.STAFF_ROLES)

incidents_router = APIRouter(prefix="/api/v1/incidents", tags=["incidents"])
correlations_router = APIRouter(prefix="/api/v1/correlations", tags=["correlations"])
staff_router = APIRouter(prefix="/api/v1/staff", tags=["staff"])


async def get_scope(current: CurrentUser = Depends(staff_only), db: AsyncSession = Depends(get_db)) -> service.StaffScope:
    return await service.staff_scope(db, current.user)


# ------------------------------------------------------------------ #
# /staff
# ------------------------------------------------------------------ #


@staff_router.get("/overview", response_model=StaffOverview)
async def staff_overview(scope: service.StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db)):
    """Real counts within the caller's department scope."""
    return await service.overview(db, scope)


@staff_router.post("/complaints/{reference}/reprocess", status_code=status.HTTP_202_ACCEPTED,
                   response_model=ReprocessResponse)
async def reprocess_complaint(reference: str, body: ReasonBody, scope: service.StaffScope = Depends(get_scope),
                              db: AsyncSession = Depends(get_db)):
    """Queue a new advisory AI analysis version. Supervisor of an involved department or admin."""
    result = await service.reprocess(db, scope, reference, body.reason)
    return ReprocessResponse(reference=result.reference, previous_version=result.previous_version,
                             analysis_version=result.analysis_version, status=result.status)


# ------------------------------------------------------------------ #
# /incidents
# ------------------------------------------------------------------ #


@incidents_router.get("", response_model=IncidentList)
async def list_incidents(
    status_filter: Literal["open", "merged", "closed", "all"] = Query("open", alias="status"),
    domain: Domain | None = Query(None),
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
    sort: Literal["updated", "priority"] = Query("updated"),
    scope: service.StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db),
):
    items, total = await service.list_incidents(db, scope, status=status_filter, domain=domain,
                                                page=page, page_size=page_size, sort=sort)
    return IncidentList(items=items, total=total, page=page, page_size=page_size)


@incidents_router.get("/{reference}", response_model=IncidentDetail)
async def incident_detail(reference: str, scope: service.StaffScope = Depends(get_scope),
                          db: AsyncSession = Depends(get_db)):
    return await service.incident_detail(db, scope, reference)


@incidents_router.get("/{reference}/complaints", response_model=list[MemberRead])
async def incident_complaints(reference: str, scope: service.StaffScope = Depends(get_scope),
                              db: AsyncSession = Depends(get_db)):
    return await service.incident_members(db, await service.get_incident(db, scope, reference))


@incidents_router.get("/{reference}/candidates", response_model=list[CandidateRead])
async def incident_candidates(
    reference: str, status_filter: CandidateStatus | None = Query(None, alias="status"),
    scope: service.StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db),
):
    return await service.incident_candidates(db, scope, reference, status=status_filter)


@incidents_router.get("/{reference}/history", response_model=IncidentHistory)
async def incident_history(reference: str, scope: service.StaffScope = Depends(get_scope),
                           db: AsyncSession = Depends(get_db)):
    items = await service.incident_history(db, scope, reference)
    return IncidentHistory(reference=reference.strip().upper(), items=items)


@incidents_router.post("/{reference}/merge", response_model=MergeResult)
async def merge_incident(reference: str, body: MergeBody, scope: service.StaffScope = Depends(get_scope),
                         db: AsyncSession = Depends(get_db)):
    """Merge this incident into `target_reference`. Supervisor of an involved department or admin."""
    source, target, moved = await service.merge_incidents(db, scope, reference, body.target_reference, body.reason)
    return MergeResult(source_reference=source.reference, target_reference=target.reference, moved_complaints=moved)


@incidents_router.post("/{reference}/split", response_model=SplitResult)
async def split_incident(reference: str, body: SplitBody, scope: service.StaffScope = Depends(get_scope),
                         db: AsyncSession = Depends(get_db)):
    """Remove complaints into a new incident or leave them standalone. History is kept."""
    incident, new, removed = await service.split_incident(db, scope, reference, body.complaint_references,
                                                          body.mode, body.reason)
    return SplitResult(incident_reference=incident.reference,
                       new_incident_reference=new.reference if new else None, removed_complaints=removed)


# ------------------------------------------------------------------ #
# /correlations
# ------------------------------------------------------------------ #


@correlations_router.get("", response_model=CandidateList)
async def list_candidates(
    status_filter: CandidateStatus | None = Query("proposed", alias="status"),
    cross_category: bool | None = Query(None),
    domain: Domain | None = Query(None),
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
    scope: service.StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db),
):
    items, total = await service.list_candidates(db, scope, status=status_filter, cross_category=cross_category,
                                                 domain=domain, page=page, page_size=page_size)
    return CandidateList(items=items, total=total, page=page, page_size=page_size)


@correlations_router.get("/{candidate_id}", response_model=CandidateRead)
async def candidate_detail(candidate_id: uuid.UUID, scope: service.StaffScope = Depends(get_scope),
                           db: AsyncSession = Depends(get_db)):
    """Component score breakdown. Scores are heuristics, not probabilities."""
    return await service.candidate_detail(db, scope, candidate_id)


@correlations_router.post("/{candidate_id}/approve", response_model=DecisionResult)
async def approve_candidate(candidate_id: uuid.UUID, body: ReasonBody,
                            scope: service.StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db)):
    """Group the pair. Approval does not establish a root cause or authorize a repair plan."""
    candidate, incident, created = await service.approve_candidate(db, scope, candidate_id, body.reason)
    (read,) = await service.candidate_reads(db, [candidate])
    return DecisionResult(candidate=read, incident_reference=incident.reference, created_incident=created)


@correlations_router.post("/{candidate_id}/reject", response_model=DecisionResult)
async def reject_candidate(candidate_id: uuid.UUID, body: ReasonBody,
                           scope: service.StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db)):
    candidate, incident_reference = await service.reject_candidate(db, scope, candidate_id, body.reason)
    (read,) = await service.candidate_reads(db, [candidate])
    return DecisionResult(candidate=read, incident_reference=incident_reference)
