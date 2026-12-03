"""/api/v1/complaints. Guests authenticate with 'Authorization: Guest <credential>'."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.exceptions import ForbiddenError
from app.modules.auth.dependencies import CurrentUser, get_current_user, require_roles
from app.modules.auth.http_security import client_ip
from app.modules.complaints import service
from app.modules.complaints.media import AUDIO_MAX_BYTES, PHOTO_MAX_BYTES, EvidenceRejectedError
from app.modules.complaints.schemas import (
    AIInsights, ComplaintDetail, ComplaintList, ComplaintSummary, EvidenceRead, SignedUrl, StatusEntry, SubmitResponse,
)
from app.modules.complaints.storage import EvidenceStore, get_evidence_store
from app.modules.incidents.service import incident_reference_for_complaint
from app.modules.users.models import User

router = APIRouter(prefix="/api/v1/complaints", tags=["complaints"])


@dataclass
class Requester:
    user: User | None
    guest_credential: str | None


async def get_requester(request: Request, db: AsyncSession = Depends(get_db)) -> Requester:
    header = (request.headers.get("authorization") or "").strip()
    scheme, _, value = header.partition(" ")
    if scheme.lower() == "bearer":
        return Requester((await get_current_user(request, db)).user, None)
    if scheme.lower() == "guest" and value.strip() and len(value.strip()) <= 200:
        return Requester(None, value.strip())
    return Requester(None, None)


async def _read(upload: UploadFile | None, limit: int, kind: str) -> bytes | None:
    if upload is None:
        return None
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise EvidenceRejectedError(kind, "too_large")
    return data


def _summary(c) -> dict:
    return dict(reference=c.reference, status=c.status, ai_status=c.ai_status, description=c.description,
                preliminary_categories=c.preliminary_categories or [], landmark=c.landmark, received_at=c.received_at)


@router.post("", status_code=status.HTTP_202_ACCEPTED, response_model=SubmitResponse)
async def submit_complaint(
    request: Request,
    description: str = Form("", max_length=4000),
    language: Literal["en", "ta", "auto"] = Form("auto"),
    latitude: float | None = Form(None),
    longitude: float | None = Form(None),
    accuracy: float | None = Form(None),
    location_source: Literal["device", "manual", "none"] = Form("device"),
    device_latitude: float | None = Form(None),
    device_longitude: float | None = Form(None),
    landmark: str | None = Form(None, max_length=200),
    captured_at: datetime | None = Form(None),
    safety_reason: str | None = Form(None, max_length=300),
    ai_consent: bool = Form(False),
    photo: UploadFile | None = File(None),
    audio: UploadFile | None = File(None),
    requester: Requester = Depends(get_requester),
    db: AsyncSession = Depends(get_db),
    store: EvidenceStore = Depends(get_evidence_store),
) -> SubmitResponse:
    if requester.user is not None and requester.user.role != "citizen":
        raise ForbiddenError("Staff accounts cannot submit citizen reports.")
    report = service.ReportInput(
        description=description, language=language, latitude=latitude, longitude=longitude, accuracy=accuracy,
        location_source=location_source if latitude is not None else "none", device_latitude=device_latitude,
        device_longitude=device_longitude, landmark=landmark, captured_at=captured_at, safety_reason=safety_reason,
        ai_consent=ai_consent,
    )
    complaint, credential = await service.submit(
        db, store, citizen=requester.user, report=report,
        photo=await _read(photo, PHOTO_MAX_BYTES, "photo"), audio=await _read(audio, AUDIO_MAX_BYTES, "audio"),
        client_ip=client_ip(request),
    )
    return SubmitResponse(reference=complaint.reference, status=complaint.status, received_at=complaint.received_at,
                          ai_processing="queued" if complaint.ai_consent else "not_requested",
                          tracking_credential=credential)


@router.get("/mine", response_model=ComplaintList)
async def my_complaints(
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=50),
    current: CurrentUser = Depends(require_roles("citizen")), db: AsyncSession = Depends(get_db),
) -> ComplaintList:
    items, total = await service.list_for_citizen(db, current.user, page, page_size)
    return ComplaintList(items=[ComplaintSummary(**_summary(c)) for c in items], total=total, page=page, page_size=page_size)


@router.get("/{reference}", response_model=ComplaintDetail)
async def complaint_detail(reference: str, requester: Requester = Depends(get_requester),
                           db: AsyncSession = Depends(get_db)) -> ComplaintDetail:
    complaint = await service.get_authorized(db, reference, citizen=requester.user, guest_credential=requester.guest_credential)
    history, evidence, analyses = await service.detail_parts(db, complaint)
    ok = {a.kind: a.result for a in analyses if a.status == "ok"}
    return ComplaintDetail(
        **_summary(complaint), submission_type=complaint.submission_type,
        description_language=complaint.description_language, latitude=complaint.latitude,
        longitude=complaint.longitude, gps_accuracy_m=complaint.gps_accuracy_m,
        location_source=complaint.location_source, captured_at=complaint.captured_at,
        safety_exception_reason=complaint.safety_exception_reason, ai_consent=complaint.ai_consent,
        verification_flags=complaint.verification_flags or {},
        history=[StatusEntry(from_status=h.from_status, to_status=h.to_status, actor_type=h.actor_type,
                             note=h.note, created_at=h.created_at) for h in history],
        evidence=[EvidenceRead(id=e.id, kind=e.kind, content_type=e.content_type, size_bytes=e.size_bytes,
                               captured_at=e.captured_at, possible_duplicate=e.duplicate_of_evidence_id is not None)
                  for e in evidence],
        ai=AIInsights(transcript=ok.get("transcription"), vision=ok.get("vision"),
                      classification=ok.get("classification"), steps={a.kind: a.status for a in analyses}),
        incident_reference=await incident_reference_for_complaint(db, complaint.id),
    )


@router.get("/{reference}/evidence/{evidence_id}/url", response_model=SignedUrl)
async def evidence_url(reference: str, evidence_id: uuid.UUID, requester: Requester = Depends(get_requester),
                       db: AsyncSession = Depends(get_db), store: EvidenceStore = Depends(get_evidence_store)) -> SignedUrl:
    complaint = await service.get_authorized(db, reference, citizen=requester.user, guest_credential=requester.guest_credential)
    evidence = await service.evidence_for(db, complaint, evidence_id)
    ttl = get_settings().SIGNED_URL_TTL_SECONDS
    return SignedUrl(url=await store.signed_url(evidence.storage_path, ttl), expires_in=ttl)
