"""Versioned reprocessing of a complaint's advisory AI steps (Spec 05, Requirement 5.3-5.4).

Reprocessing increments `analysis_version`, moves the complaint back to
`processing` and enqueues `complaint:<id>:pipeline:v<n>`. Stored evidence is
reused, earlier analyses are kept, and steps with an earlier 'ok' result are
not rerun. The complaint reference never changes and no complaint is created.

The HTTP route owns department scoping; this service enforces the role,
conflict and rate-limit rules so every caller gets them.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AppValidationError, ConflictError, ForbiddenError, NotFoundError, TooManyRequestsError
from app.core.timeutil import as_utc, utcnow
from app.modules.audit import service as audit
from app.modules.audit.models import AuditLog
from app.modules.complaints.models import Complaint, ComplaintStatusHistory
from app.modules.users.models import User
from app.workers.models import ProcessingJob
from app.workers.queue import ACTIVE_STATUSES, PIPELINE_KIND, new_job, pipeline_job_key

REPROCESS_ACTION = "complaint.reprocess_requested"
REPROCESS_ROLES = ("supervisor", "admin")
MAX_REASON_LENGTH = 500
RATE_WINDOW = timedelta(hours=1)
HISTORY_NOTE = "Advisory AI review requested again by staff."


@dataclass(frozen=True)
class ReprocessResult:
    complaint_id: uuid.UUID
    reference: str
    previous_version: int
    analysis_version: int
    job_id: uuid.UUID
    job_key: str
    status: str


def _retry_after(oldest: datetime | None, now: datetime) -> int:
    if oldest is None:
        return int(RATE_WINDOW.total_seconds())
    return max(1, int((as_utc(oldest) + RATE_WINDOW - now).total_seconds()) + 1)


async def _check_rate(session: AsyncSession, complaint: Complaint, actor: User, now: datetime) -> None:
    """Per-complaint and per-actor hourly limits, counted from persisted rows (restart-safe)."""
    limit = get_settings().REPROCESS_MAX_PER_HOUR
    cutoff = now - RATE_WINDOW
    per_complaint = (await session.execute(
        select(func.count(), func.min(ProcessingJob.created_at)).where(
            ProcessingJob.complaint_id == complaint.id,
            ProcessingJob.kind == PIPELINE_KIND,
            ProcessingJob.idempotency_key != pipeline_job_key(complaint.id, 1),  # the original submission
            ProcessingJob.created_at >= cutoff,
        )
    )).one()
    if per_complaint[0] >= limit:
        raise TooManyRequestsError(_retry_after(per_complaint[1], now))
    per_actor = (await session.execute(
        select(func.count(), func.min(AuditLog.occurred_at)).where(
            AuditLog.action_code == REPROCESS_ACTION,
            AuditLog.actor_user_id == actor.id,
            AuditLog.occurred_at >= cutoff,
        )
    )).one()
    if per_actor[0] >= limit:
        raise TooManyRequestsError(_retry_after(per_actor[1], now))


async def reprocess_complaint(session: AsyncSession, complaint_id: uuid.UUID, actor: User, reason: str) -> ReprocessResult:
    """Queue a new analysis version for one complaint and commit.

    Raises ForbiddenError (role), AppValidationError (reason), NotFoundError,
    ConflictError (a pipeline or correlation job is queued or running) and
    TooManyRequestsError (hourly limit).
    """
    if actor is None or actor.role not in REPROCESS_ROLES or not getattr(actor, "is_active", True):
        raise ForbiddenError()
    reason = (reason or "").strip()
    if not reason:
        raise AppValidationError("A reason is required to reprocess a complaint.")
    if len(reason) > MAX_REASON_LENGTH:
        raise AppValidationError(f"The reason must be at most {MAX_REASON_LENGTH} characters.")

    # Row lock (PostgreSQL) serializes concurrent requests for the same complaint.
    complaint = await session.scalar(
        select(Complaint).where(Complaint.id == complaint_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if complaint is None:
        raise NotFoundError("Complaint not found.")
    active = await session.scalar(select(ProcessingJob.id).where(
        ProcessingJob.complaint_id == complaint.id, ProcessingJob.status.in_(ACTIVE_STATUSES),
    ).limit(1))
    if active is not None:
        raise ConflictError("A processing job is already active for this complaint.")
    now = utcnow()
    await _check_rate(session, complaint, actor, now)

    previous = int(complaint.analysis_version or 1)
    version = previous + 1
    complaint.analysis_version = version
    session.add(ComplaintStatusHistory(complaint_id=complaint.id, from_status=complaint.status, to_status="processing",
                                       actor_type="staff", actor_user_id=actor.id, note=HISTORY_NOTE))
    complaint.status = "processing"
    complaint.ai_status = "processing"
    job = new_job(PIPELINE_KIND, complaint.id, version)
    session.add(job)
    await session.flush()
    await audit.record(session, action_code=REPROCESS_ACTION, actor_user_id=actor.id, detail={
        "complaint_id": str(complaint.id), "complaint_reference": complaint.reference,
        "from_version": previous, "to_version": version, "job_id": str(job.id), "reason": reason,
    })
    await session.commit()
    return ReprocessResult(complaint_id=complaint.id, reference=complaint.reference, previous_version=previous,
                           analysis_version=version, job_id=job.id, job_key=job.idempotency_key,
                           status=complaint.status)
