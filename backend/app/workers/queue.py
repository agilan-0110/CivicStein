"""Job kinds, idempotency keys and enqueue helpers.

Kept separate from `jobs.py` so the pipeline can enqueue follow-up work
without importing the worker (which imports the pipeline).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timeutil import utcnow
from app.intelligence.reasoning.models import (
    STATUS_PENDING,
    STATUS_SUPERSEDED,
    TRIGGER_MEMBERSHIP,
    TRIGGERS,
    IncidentIntelligence,
)
from app.intelligence.reasoning.prompts import PROMPT_VERSION
from app.modules.incidents.models import INCIDENT_OPEN, Incident
from app.workers.models import ProcessingJob

PIPELINE_KIND = "complaint_pipeline"
CORRELATION_KIND = "complaint_correlation"
INTELLIGENCE_KIND = "incident_intelligence"
COMPLAINT_KINDS = (PIPELINE_KIND, CORRELATION_KIND)
ACTIVE_STATUSES = ("queued", "running")
MAX_KEY_LENGTH = 120  # processing_jobs.idempotency_key


def pipeline_job_key(complaint_id: uuid.UUID, version: int = 1) -> str:
    return f"complaint:{complaint_id}:pipeline:v{int(version)}"


def correlation_job_key(complaint_id: uuid.UUID, version: int = 1) -> str:
    return f"complaint:{complaint_id}:correlation:v{int(version)}"


def intelligence_job_key(incident_id: uuid.UUID, version: int) -> str:
    return f"incident:{incident_id}:intelligence:v{int(version)}"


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


async def enqueue_incident_intelligence(
    db: AsyncSession,
    incident: Incident | None,
    *,
    trigger: str = TRIGGER_MEMBERSHIP,
    requested_by: uuid.UUID | None = None,
    reason: str | None = None,
) -> ProcessingJob | None:
    """Queue intelligence version n+1 for an open incident. Flushes, never commits.

    In the caller's transaction: increments `incidents.intelligence_version`,
    marks every earlier non-superseded result stale (the latest one included),
    inserts the `pending` result row for the new version and the job keyed
    `incident:<id>:intelligence:v<n>`. Returns None (and changes nothing) for a
    missing or merged incident, or when that key already exists.
    """
    if incident is None or incident.status != INCIDENT_OPEN:
        return None
    if trigger not in TRIGGERS:
        raise ValueError(f"Unknown intelligence trigger: {trigger}")
    version = int(incident.intelligence_version or 0) + 1
    key = intelligence_job_key(incident.id, version)
    if await db.scalar(select(ProcessingJob.id).where(ProcessingJob.idempotency_key == key)) is not None:
        return None
    if await db.scalar(select(IncidentIntelligence.id).where(
        IncidentIntelligence.incident_id == incident.id, IncidentIntelligence.version == version,
    )) is not None:
        return None
    incident.intelligence_version = version
    await db.execute(
        update(IncidentIntelligence)
        .where(IncidentIntelligence.incident_id == incident.id, IncidentIntelligence.version < version,
               IncidentIntelligence.status != STATUS_SUPERSEDED, IncidentIntelligence.is_stale.is_(False))
        .values(is_stale=True, updated_at=utcnow())
        .execution_options(synchronize_session="fetch")
    )
    db.add(IncidentIntelligence(
        incident_id=incident.id, version=version, status=STATUS_PENDING, trigger=trigger,
        requested_by_user_id=requested_by, request_reason=reason[:500] if reason else None,
        prompt_version=PROMPT_VERSION,
    ))
    job = ProcessingJob(
        kind=INTELLIGENCE_KIND, complaint_id=None, incident_id=incident.id, status="queued",
        max_attempts=get_settings().JOB_MAX_ATTEMPTS, run_after=utcnow(), idempotency_key=key,
    )
    db.add(job)
    await db.flush()
    return job
