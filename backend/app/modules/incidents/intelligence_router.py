"""Staff intelligence endpoints (Spec 07, Requirement 7). Static suffixes under `/{reference}`.

Officials, supervisors and administrators only; department scope gives 404 when out of scope.
Reads accept `?version=n`; the default is the newest finished result.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.modules.incidents import intelligence_service as intel
from app.modules.incidents import service
from app.modules.incidents.intelligence_schemas import (
    CitationsResponse,
    GenerateResponse,
    GraphResponse,
    HypothesesResponse,
    IntelligenceHistory,
    IntelligenceSummary,
    PriorityResponse,
    RisksResponse,
)
from app.modules.incidents.router import get_scope
from app.modules.incidents.schemas import ReasonBody

intelligence_router = APIRouter(prefix="/api/v1/incidents", tags=["intelligence"])
VersionQuery = Query(None, ge=1, description="Result version; defaults to the newest finished result.")


@intelligence_router.get("/{reference}/intelligence", response_model=IntelligenceSummary)
async def intelligence_summary(reference: str, version: int | None = VersionQuery,
                               scope: service.StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db)):
    return await intel.summary(db, scope, reference, version)


@intelligence_router.get("/{reference}/intelligence/hypotheses", response_model=HypothesesResponse)
async def intelligence_hypotheses(reference: str, version: int | None = VersionQuery,
                                  scope: service.StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db)):
    """Unverified root cause hypotheses with resolved references."""
    return await intel.hypotheses(db, scope, reference, version)


@intelligence_router.get("/{reference}/intelligence/risks", response_model=RisksResponse)
async def intelligence_risks(reference: str, version: int | None = VersionQuery,
                             scope: service.StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db)):
    """Scenario-based conditional risks, including candidates the model did not select."""
    return await intel.risks(db, scope, reference, version)


@intelligence_router.get("/{reference}/intelligence/priority", response_model=PriorityResponse)
async def intelligence_priority(reference: str, version: int | None = VersionQuery,
                                scope: service.StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db)):
    """Heuristic priority breakdown, not an official commitment."""
    return await intel.priority(db, scope, reference, version)


@intelligence_router.get("/{reference}/intelligence/graph", response_model=GraphResponse)
async def intelligence_graph(reference: str, version: int | None = VersionQuery,
                             scope: service.StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db)):
    """Nodes and edges of the selected result only."""
    return await intel.graph(db, scope, reference, version)


@intelligence_router.get("/{reference}/intelligence/citations", response_model=CitationsResponse)
async def intelligence_citations(reference: str, version: int | None = VersionQuery,
                                 scope: service.StaffScope = Depends(get_scope), db: AsyncSession = Depends(get_db)):
    return await intel.citations(db, scope, reference, version)


@intelligence_router.get("/{reference}/intelligence/history", response_model=IntelligenceHistory)
async def intelligence_history(reference: str, scope: service.StaffScope = Depends(get_scope),
                               db: AsyncSession = Depends(get_db)):
    return await intel.history(db, scope, reference)


@intelligence_router.post("/{reference}/intelligence/generate", status_code=status.HTTP_202_ACCEPTED,
                          response_model=GenerateResponse)
async def intelligence_generate(reference: str, body: ReasonBody, scope: service.StaffScope = Depends(get_scope),
                                db: AsyncSession = Depends(get_db)):
    """Queue a reanalysis. Reason required; audited; rate limited; 409 while a job is active."""
    return await intel.generate(db, scope, reference, body.reason)
