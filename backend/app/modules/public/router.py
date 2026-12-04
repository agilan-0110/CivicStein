"""/api/v1/public: unauthenticated, sanitized and rate limited (Spec 10)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import TooManyRequestsError
from app.modules.auth.http_security import client_ip
from app.modules.auth.throttle import public_read_retry_after
from app.modules.public import service
from app.modules.public.service import PublicIncidentDetail, PublicIncidentList

router = APIRouter(prefix="/api/v1/public", tags=["public"])
Domain = Literal["roads", "water_supply", "drainage", "streetlights", "electricity"]
PublicStatus = Literal["reported", "repair_planned", "repair_in_progress", "awaiting_verification", "resolved"]


async def _throttle(request: Request, db: AsyncSession) -> None:
    retry = await public_read_retry_after(db, client_ip(request))
    await db.commit()
    if retry is not None:
        raise TooManyRequestsError(retry)


@router.get("/incidents", response_model=PublicIncidentList)
async def public_incidents(request: Request, domain: Domain | None = None, status: PublicStatus | None = None,
                           page: int = Query(1, ge=1), page_size: int = Query(100, ge=1, le=200),
                           db: AsyncSession = Depends(get_db)) -> PublicIncidentList:
    await _throttle(request, db)
    return await service.list_public(db, domain=domain, status=status, page=page, page_size=page_size)


@router.get("/incidents/{reference}", response_model=PublicIncidentDetail)
async def public_incident(reference: str, request: Request, db: AsyncSession = Depends(get_db)) -> PublicIncidentDetail:
    await _throttle(request, db)
    return await service.public_detail(db, reference)
