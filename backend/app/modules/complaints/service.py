"""Complaint submission and access rules (Spec 03)."""

from __future__ import annotations

import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AppError, NotFoundError, TooManyRequestsError
from app.core.timeutil import as_utc, utcnow
from app.intelligence.models import AIAnalysis
from app.modules.auth import throttle
from app.modules.auth.tokens import (
    bind_credential_to_resource, generate_guest_credential, hash_guest_credential, verify_guest_credential,
)
from app.modules.complaints.media import NEAR_DUPLICATE_DISTANCE, MediaInfo, hamming, validate_audio, validate_photo
from app.modules.complaints.models import Complaint, ComplaintStatusHistory, Evidence
from app.modules.complaints.storage import EvidenceStore, StorageUnavailableError
from app.modules.users.models import User
from app.workers.jobs import new_pipeline_job

logger = logging.getLogger(__name__)
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class ReportInvalidError(AppError):
    status_code = 422
    code = "REPORT_INVALID"

    def __init__(self, rule: str) -> None:
        super().__init__(message="The report is incomplete.", detail={"rule": rule})


def new_reference(now: datetime | None = None) -> str:
    year = (now or utcnow()).year
    return f"CS-{year}-" + "".join(secrets.choice(_ALPHABET) for _ in range(8))


@dataclass
class ReportInput:
    description: str
    language: str
    latitude: float | None
    longitude: float | None
    accuracy: float | None
    location_source: str
    device_latitude: float | None
    device_longitude: float | None
    landmark: str | None
    captured_at: datetime | None
    safety_reason: str | None
    ai_consent: bool


def _validate_coordinates(lat: float | None, lng: float | None) -> None:
    if (lat is None) != (lng is None):
        raise ReportInvalidError("incomplete_coordinates")
    if lat is not None and not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ReportInvalidError("invalid_coordinates")


async def _duplicate_of(db: AsyncSession, info: MediaInfo) -> tuple[uuid.UUID | None, str | None]:
    exact = await db.scalar(select(Evidence.id).where(Evidence.kind == "photo", Evidence.sha256 == info.sha256).limit(1))
    if exact:
        return exact, "exact"
    rows = await db.execute(
        select(Evidence.id, Evidence.perceptual_hash).where(Evidence.kind == "photo", Evidence.perceptual_hash.is_not(None))
        .order_by(Evidence.created_at.desc()).limit(500)
    )
    for evidence_id, phash in rows.all():
        if info.perceptual_hash and hamming(info.perceptual_hash, phash) <= NEAR_DUPLICATE_DISTANCE:
            return evidence_id, "near"
    return None, None


async def submit(db: AsyncSession, store: EvidenceStore, *, citizen: User | None, report: ReportInput,
                 photo: bytes | None, audio: bytes | None, client_ip: str) -> tuple[Complaint, str | None]:
    if citizen is None:
        retry = await throttle.guest_report_retry_after(db, client_ip)
        await db.commit()
        if retry:
            raise TooManyRequestsError(retry)

    description = report.description.strip()
    if not description and not audio:
        raise ReportInvalidError("description_or_audio_required")
    _validate_coordinates(report.latitude, report.longitude)
    _validate_coordinates(report.device_latitude, report.device_longitude)
    if report.accuracy is not None and report.accuracy < 0:
        raise ReportInvalidError("invalid_accuracy")
    safety = (report.safety_reason or "").strip() or None
    if (photo is None or report.latitude is None) and not safety:
        raise ReportInvalidError("safety_reason_required")
    if report.location_source == "manual" and report.latitude is None:
        raise ReportInvalidError("manual_location_required")

    photo_info = validate_photo(photo) if photo is not None else None
    audio_info = validate_audio(audio) if audio is not None else None

    complaint_id = uuid.uuid4()
    now = utcnow()
    uploads: list[tuple[str, MediaInfo, str]] = []
    try:
        for kind, info, data in (("photo", photo_info, photo), ("audio", audio_info, audio)):
            if info is None:
                continue
            path = f"complaints/{now:%Y/%m}/{complaint_id}/{uuid.uuid4().hex}.{info.extension}"
            await store.upload(path, data, info.content_type)
            uploads.append((kind, info, path))
    except Exception as exc:  # noqa: BLE001
        await _cleanup(store, [p for _, _, p in uploads])
        logger.warning("Evidence upload failed", extra={"exception_type": type(exc).__name__})
        raise StorageUnavailableError() from None

    flags: dict[str, object] = {}
    if photo_info is None:
        flags["no_photo"] = True
    if report.latitude is None:
        flags["no_gps"] = True
    if report.accuracy is not None and report.accuracy > 100:
        flags["low_gps_accuracy"] = True
    if report.location_source == "manual":
        flags["citizen_selected_location"] = True
    captured = as_utc(report.captured_at) if report.captured_at else None
    if captured and (captured > now + timedelta(minutes=5) or captured < now - timedelta(days=1)):
        flags["capture_time_mismatch"] = True

    credential = None
    try:
        reference = new_reference(now)
        while await db.scalar(select(Complaint.id).where(Complaint.reference == reference)):
            reference = new_reference(now)
        complaint = Complaint(
            id=complaint_id, reference=reference, citizen_id=citizen.id if citizen else None,
            submission_type="citizen" if citizen else "guest", description=description[:4000],
            description_language=report.language, status="submitted", latitude=report.latitude,
            longitude=report.longitude, gps_accuracy_m=report.accuracy, location_source=report.location_source,
            device_latitude=report.device_latitude, device_longitude=report.device_longitude,
            landmark=(report.landmark or "").strip()[:200] or None, captured_at=captured, received_at=now,
            safety_exception_reason=safety[:300] if safety else None, ai_consent=report.ai_consent,
            ai_status="queued" if report.ai_consent else "skipped", preliminary_categories=[],
        )
        if citizen is None:
            credential = generate_guest_credential()
            complaint.tracking_binding = bind_credential_to_resource(hash_guest_credential(credential), complaint_id)
        for kind, info, path in uploads:
            duplicate, how = (await _duplicate_of(db, info)) if kind == "photo" else (None, None)
            if how:
                flags["possible_duplicate_photo"] = how
            db.add(Evidence(complaint_id=complaint_id, kind=kind, storage_path=path, content_type=info.content_type,
                            size_bytes=info.size_bytes, sha256=info.sha256, perceptual_hash=info.perceptual_hash,
                            width=info.width, height=info.height, duplicate_of_evidence_id=duplicate, captured_at=captured))
        complaint.verification_flags = flags
        db.add(complaint)
        await db.flush()
        db.add(ComplaintStatusHistory(complaint_id=complaint_id, from_status=None, to_status="submitted",
                                      actor_type="citizen" if citizen else "guest",
                                      actor_user_id=citizen.id if citizen else None, note="Report received."))
        db.add(new_pipeline_job(complaint_id))
        await db.commit()
    except Exception as exc:  # noqa: BLE001
        await db.rollback()
        await _cleanup(store, [p for _, _, p in uploads])
        logger.warning("Complaint transaction failed", extra={"exception_type": type(exc).__name__})
        raise StorageUnavailableError() from None
    logger.info("Complaint submitted", extra={"complaint_id": str(complaint_id), "submission_type": complaint.submission_type})
    return complaint, credential


async def _cleanup(store: EvidenceStore, paths: list[str]) -> None:
    if not paths:
        return
    try:
        await store.delete(paths)
    except Exception as exc:  # noqa: BLE001
        logger.error("Evidence cleanup failed", extra={"exception_type": type(exc).__name__, "objects": len(paths)})


async def get_authorized(db: AsyncSession, reference: str, *, citizen: User | None, guest_credential: str | None) -> Complaint:
    """Owner citizen or matching guest credential only. Everything else is 404."""
    complaint = await db.scalar(select(Complaint).where(Complaint.reference == reference.strip().upper()[:20]))
    if complaint is None:
        raise NotFoundError()
    if citizen is not None and citizen.role == "citizen" and complaint.citizen_id == citizen.id:
        return complaint
    if guest_credential and complaint.tracking_binding and verify_guest_credential(
        guest_credential, complaint.tracking_binding, complaint.id
    ):
        return complaint
    raise NotFoundError()


async def list_for_citizen(db: AsyncSession, citizen: User, page: int, page_size: int) -> tuple[list[Complaint], int]:
    condition = Complaint.citizen_id == citizen.id
    total = int(await db.scalar(select(func.count()).select_from(Complaint).where(condition)) or 0)
    rows = await db.scalars(select(Complaint).where(condition).order_by(Complaint.created_at.desc())
                            .offset((page - 1) * page_size).limit(page_size))
    return list(rows), total


async def detail_parts(db: AsyncSession, complaint: Complaint):
    history = list(await db.scalars(select(ComplaintStatusHistory).where(ComplaintStatusHistory.complaint_id == complaint.id)
                                    .order_by(ComplaintStatusHistory.created_at)))
    evidence = list(await db.scalars(select(Evidence).where(Evidence.complaint_id == complaint.id).order_by(Evidence.created_at)))
    analyses = list(await db.scalars(select(AIAnalysis).where(AIAnalysis.complaint_id == complaint.id)))
    return history, evidence, analyses


async def evidence_for(db: AsyncSession, complaint: Complaint, evidence_id: uuid.UUID) -> Evidence:
    evidence = await db.scalar(select(Evidence).where(Evidence.id == evidence_id, Evidence.complaint_id == complaint.id))
    if evidence is None:
        raise NotFoundError()
    return evidence
