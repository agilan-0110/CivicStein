"""PostgreSQL-backed durable jobs with atomic claims, leases and bounded retries."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timeutil import utcnow
from app.intelligence.pipeline import finalize, run_complaint_pipeline
from app.intelligence.providers import ProviderError
from app.workers.models import ProcessingJob

logger = logging.getLogger(__name__)
PIPELINE_KIND = "complaint_pipeline"


def new_pipeline_job(complaint_id: uuid.UUID) -> ProcessingJob:
    return ProcessingJob(
        kind=PIPELINE_KIND, complaint_id=complaint_id, status="queued",
        max_attempts=get_settings().JOB_MAX_ATTEMPTS, run_after=utcnow(),
        idempotency_key=f"complaint:{complaint_id}:pipeline:v1",
    )


def _eligible(now):
    return or_(
        and_(ProcessingJob.status == "queued", ProcessingJob.run_after <= now),
        and_(ProcessingJob.status == "running", ProcessingJob.lease_expires_at < now),
    )


async def claim_next(db: AsyncSession) -> ProcessingJob | None:
    """Conditional UPDATE: only one claimant can win a given job."""
    now = utcnow()
    candidate = await db.scalar(select(ProcessingJob.id).where(_eligible(now)).order_by(ProcessingJob.created_at).limit(1))
    if candidate is None:
        return None
    result = await db.execute(
        update(ProcessingJob)
        .where(ProcessingJob.id == candidate, _eligible(now))
        .values(status="running", attempts=ProcessingJob.attempts + 1,
                lease_expires_at=now + timedelta(seconds=get_settings().JOB_LEASE_SECONDS), updated_at=now)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    if result.rowcount != 1:
        return None
    return await db.scalar(select(ProcessingJob).where(ProcessingJob.id == candidate).execution_options(populate_existing=True))


async def _settle(db: AsyncSession, job_id: uuid.UUID, **values: Any) -> None:
    await db.execute(update(ProcessingJob).where(ProcessingJob.id == job_id)
                     .values(lease_expires_at=None, updated_at=utcnow(), **values)
                     .execution_options(synchronize_session=False))
    await db.commit()


async def run_once(session_factory: Any, store: Any, providers: Any) -> bool:
    async with session_factory() as db:
        job = await claim_next(db)
        if job is None:
            return False
        job_id, complaint_id, attempts, max_attempts = job.id, job.complaint_id, job.attempts, job.max_attempts
        if attempts > max_attempts:  # a stale lease consumed the final attempt
            await finalize(db, complaint_id)
            await _settle(db, job_id, status="failed", last_error_code="attempts_exhausted")
            return True
        final = attempts >= max_attempts
        try:
            await run_complaint_pipeline(db, complaint_id, store, providers, final_attempt=final)
            await _settle(db, job_id, status="succeeded", last_error_code=None)
        except ProviderError as exc:
            await db.rollback()
            delay = 30 * 2 ** (attempts - 1)
            await _settle(db, job_id, status="queued", last_error_code=exc.code, run_after=utcnow() + timedelta(seconds=delay))
            logger.info("Job rescheduled", extra={"job_id": str(job_id), "error_code": exc.code})
        except Exception as exc:  # noqa: BLE001
            await db.rollback()
            logger.error("Job failed", extra={"job_id": str(job_id), "exception_type": type(exc).__name__})
            if final:
                await finalize(db, complaint_id)
                await _settle(db, job_id, status="failed", last_error_code="internal_error")
            else:
                await _settle(db, job_id, status="queued", last_error_code="internal_error",
                              run_after=utcnow() + timedelta(seconds=30 * 2 ** (attempts - 1)))
        return True


async def worker_loop(stop: asyncio.Event) -> None:
    """In-process worker. Restart-safe: leases make abandoned jobs claimable again."""
    from app.core.database import get_session_factory
    from app.intelligence.providers import get_providers
    from app.modules.complaints.storage import get_evidence_store

    poll = get_settings().WORKER_POLL_SECONDS
    logger.info("Processing worker started")
    while not stop.is_set():
        try:
            worked = await run_once(get_session_factory(), get_evidence_store(), get_providers())
        except Exception as exc:  # noqa: BLE001  (database briefly unavailable on free tier)
            logger.warning("Worker iteration failed", extra={"exception_type": type(exc).__name__})
            worked = False
        if not worked:
            try:
                await asyncio.wait_for(stop.wait(), timeout=poll)
            except asyncio.TimeoutError:
                pass
