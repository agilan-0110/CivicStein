"""Job kinds, idempotency keys and enqueue helpers.

Kept separate from `jobs.py` so the pipeline can enqueue follow-up work
without importing the worker (which imports the pipeline).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timeutil import utcnow
from app.workers.models import ProcessingJob

PIPELINE_KIND = "complaint_pipeline"
CORRELATION_KIND = "complaint_correlation"
ACTIVE_STATUSES = ("queued", "running")


def pipeline_job_key(complaint_id: uuid.UUID, version: int = 1) -> str:
    return f"complaint:{complaint_id}:pipeline:v{int(version)}"


def correlation_job_key(complaint_id: uuid.UUID, version: int = 1) -> str:
    return f"complaint:{complaint_id}:correlation:v{int(version)}"


_KEYS = {PIPELINE_KIND: pipeline_job_key, CORRELATION_KIND: correlation_job_key}


def new_job(kind: str, complaint_id: uuid.UUID, version: int = 1) -> ProcessingJob:
    return ProcessingJob(
        kind=kind, complaint_id=complaint_id, status="queued",
        max_attempts=get_settings().JOB_MAX_ATTEMPTS, run_after=utcnow(),
        idempotency_key=_KEYS[kind](complaint_id, version),
    )


async def enqueue_once(db: AsyncSession, kind: str, complaint_id: uuid.UUID, version: int = 1) -> ProcessingJob | None:
    """Add a job unless one with the same idempotency key exists. Does not commit.

    Returns the new job, or None when it already existed. The unique key also
    guards concurrent callers at commit time.
    """
    key = _KEYS[kind](complaint_id, version)
    if await db.scalar(select(ProcessingJob.id).where(ProcessingJob.idempotency_key == key)) is not None:
        return None
    job = new_job(kind, complaint_id, version)
    db.add(job)
    return job
