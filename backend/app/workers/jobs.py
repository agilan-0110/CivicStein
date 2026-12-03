"""PostgreSQL-backed durable jobs with atomic claims, leases and bounded retries.

Job kinds:
- `complaint_pipeline`: advisory AI steps, then finalize (which enqueues correlation).
- `complaint_correlation`: embedding, candidate search, scoring and proposal.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timeutil import utcnow
from app.intelligence.correlation.engine import CorrelationConflictError, CorrelationResult, correlate_complaint
from app.intelligence.embeddings import Embedder, embed_complaint
from app.intelligence.pipeline import finalize, run_complaint_pipeline
from app.intelligence.providers import ProviderError
from app.modules.complaints.models import Complaint
from app.workers.models import ProcessingJob
from app.workers.queue import CORRELATION_KIND, PIPELINE_KIND, new_job

logger = logging.getLogger(__name__)
__all__ = ["CORRELATION_KIND", "PIPELINE_KIND", "claim_next", "new_pipeline_job", "run_once", "worker_loop"]


def new_pipeline_job(complaint_id: uuid.UUID, version: int = 1) -> ProcessingJob:
    return new_job(PIPELINE_KIND, complaint_id, version)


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


def _backoff(attempts: int) -> timedelta:
    return timedelta(seconds=30 * 2 ** (attempts - 1))


@dataclass
class CorrelationJobOutcome:
    embedding_missing_reason: str | None
    correlation: CorrelationResult | None


async def run_correlation_job(db: AsyncSession, complaint_id: uuid.UUID, providers: Any, *,
                              embedder: Embedder | None = None) -> CorrelationJobOutcome:
    """Ensure the embedding (normally already stored at finalize), then correlate.

    A missing embedding is a missing signal, not a failure.
    """
    complaint = await db.get(Complaint, complaint_id)
    if complaint is None:
        return CorrelationJobOutcome(None, None)
    outcome = await embed_complaint(db, complaint, embedder=embedder, providers=providers)
    await db.commit()  # keep the embedding even if correlation hits a conflict and retries
    if outcome.missing:
        logger.info("Correlating without semantic signal",
                    extra={"complaint_id": str(complaint_id), "code": outcome.missing_reason})
    result = await correlate_complaint(db, complaint_id, commit=True)
    return CorrelationJobOutcome(outcome.missing_reason, result)


async def _run_pipeline_job(db, job_id, complaint_id, attempts, max_attempts, store, providers, embedder) -> None:
    if attempts > max_attempts:  # a stale lease consumed the final attempt
        await finalize(db, complaint_id, providers=providers, embedder=embedder)
        await _settle(db, job_id, status="failed", last_error_code="attempts_exhausted")
        return
    final = attempts >= max_attempts
    try:
        await run_complaint_pipeline(db, complaint_id, store, providers, final_attempt=final, embedder=embedder)
        await _settle(db, job_id, status="succeeded", last_error_code=None)
    except ProviderError as exc:
        await db.rollback()
        await _settle(db, job_id, status="queued", last_error_code=exc.code, run_after=utcnow() + _backoff(attempts))
        logger.info("Job rescheduled", extra={"job_id": str(job_id), "error_code": exc.code})
    except Exception as exc:  # noqa: BLE001
        await db.rollback()
        logger.error("Job failed", extra={"job_id": str(job_id), "exception_type": type(exc).__name__})
        if final:
            await finalize(db, complaint_id, providers=providers, embedder=embedder)
            await _settle(db, job_id, status="failed", last_error_code="internal_error")
        else:
            await _settle(db, job_id, status="queued", last_error_code="internal_error",
                          run_after=utcnow() + _backoff(attempts))


async def _run_correlation_job(db, job_id, complaint_id, attempts, max_attempts, providers, embedder) -> None:
    if attempts > max_attempts:
        await _settle(db, job_id, status="failed", last_error_code="attempts_exhausted")
        return
    final = attempts >= max_attempts
    try:
        await run_correlation_job(db, complaint_id, providers, embedder=embedder)
        await _settle(db, job_id, status="succeeded", last_error_code=None)
    except CorrelationConflictError:
        await db.rollback()
        if final:
            await _settle(db, job_id, status="failed", last_error_code="correlation_conflict")
        else:  # the rerun sees the committed state; retry soon
            await _settle(db, job_id, status="queued", last_error_code="correlation_conflict",
                          run_after=utcnow() + timedelta(seconds=2 * attempts))
        logger.info("Correlation conflict", extra={"job_id": str(job_id), "final": final})
    except Exception as exc:  # noqa: BLE001
        await db.rollback()
        logger.error("Job failed", extra={"job_id": str(job_id), "exception_type": type(exc).__name__})
        if final:
            await _settle(db, job_id, status="failed", last_error_code="internal_error")
        else:
            await _settle(db, job_id, status="queued", last_error_code="internal_error",
                          run_after=utcnow() + _backoff(attempts))


async def run_once(session_factory: Any, store: Any, providers: Any, *, embedder: Embedder | None = None) -> bool:
    async with session_factory() as db:
        job = await claim_next(db)
        if job is None:
            return False
        job_id, kind, complaint_id = job.id, job.kind, job.complaint_id
        attempts, max_attempts = job.attempts, job.max_attempts
        if kind == PIPELINE_KIND:
            await _run_pipeline_job(db, job_id, complaint_id, attempts, max_attempts, store, providers, embedder)
        elif kind == CORRELATION_KIND:
            await _run_correlation_job(db, job_id, complaint_id, attempts, max_attempts, providers, embedder)
        else:
            logger.error("Unknown job kind", extra={"job_id": str(job_id), "kind": kind})
            await _settle(db, job_id, status="failed", last_error_code="unknown_kind")
        return True


async def worker_loop(stop: asyncio.Event) -> None:
    """In-process worker. Restart-safe: leases make abandoned jobs claimable again.

    The embedding model is not loaded here; it loads lazily on the first correlation job.
    """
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
