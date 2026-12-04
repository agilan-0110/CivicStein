"""Correlation jobs from the AI pipeline and versioned reprocessing (Spec 05, Requirements 5.1-5.4).

Runs the durable worker end to end on isolated SQLite with scripted fake
providers and the deterministic hash embedder. All complaints are synthetic.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from app.core.config import get_settings
from app.core.exceptions import AppValidationError, ConflictError, ForbiddenError, TooManyRequestsError
from app.core.timeutil import utcnow
from app.intelligence.embeddings import FakeEmbedder
from app.intelligence.models import AIAnalysis, ComplaintEmbedding
from app.intelligence.pipeline import finalize
from app.intelligence.reprocess import REPROCESS_ACTION, reprocess_complaint
from app.modules.audit.models import AuditLog
from app.modules.complaints.models import Complaint, ComplaintStatusHistory, Evidence
from app.modules.incidents.models import CorrelationCandidate, Incident, IncidentComplaint, IncidentEvent
from app.modules.users.models import User
from app.workers.jobs import run_once
from app.workers.models import ProcessingJob
from app.workers.queue import COMPLAINT_KINDS, CORRELATION_KIND
from tests.auth_helpers import WATER_ID, create_user
from tests.report_helpers import MALFORMED, FakeProviders, store, submit  # noqa: F401


async def _count(factory, model, *where) -> int:
    async with factory() as s:
        return await s.scalar(select(func.count()).select_from(model).where(*where))


async def _complaints(factory) -> list[Complaint]:
    async with factory() as s:
        return list(await s.scalars(select(Complaint).order_by(Complaint.created_at)
                                    .execution_options(populate_existing=True)))


async def _jobs(factory, kind: str | None = None) -> list[ProcessingJob]:
    async with factory() as s:
        q = select(ProcessingJob).order_by(ProcessingJob.created_at).execution_options(populate_existing=True)
        if kind:
            q = q.where(ProcessingJob.kind == kind)
        return list(await s.scalars(q))


async def _drain(factory, store, providers, embedder) -> int:
    # Complaint jobs only. Spec 07 auto-grouping also enqueues an incident
    # intelligence job; those are covered in test_intelligence_jobs.py.
    runs = 0
    while await run_once(factory, store, providers, embedder=embedder, kinds=COMPLAINT_KINDS):
        runs += 1
        assert runs < 50
    return runs


async def _requeue_all(factory) -> None:
    async with factory() as s:
        await s.execute(update(ProcessingJob).values(status="queued", attempts=0, run_after=utcnow() - timedelta(seconds=1)))
        await s.commit()


async def _settle_all(factory) -> None:
    async with factory() as s:
        await s.execute(update(ProcessingJob).values(status="succeeded"))
        await s.commit()


async def _user(factory, email: str, role: str) -> User:
    uid = await create_user(factory, email=email, role=role,
                            department_id=WATER_ID if role in ("official", "supervisor") else None)
    async with factory() as s:
        return await s.get(User, uid)


GRAPH_TABLES = (CorrelationCandidate, IncidentComplaint, IncidentEvent, Incident, ComplaintEmbedding)


async def test_finalize_enqueues_exactly_one_correlation_job(client, auth_db, store):
    await submit(client)
    providers, embedder = FakeProviders(), FakeEmbedder()
    assert await run_once(auth_db, store, providers, embedder=embedder)  # pipeline job
    (complaint,) = await _complaints(auth_db)
    jobs = await _jobs(auth_db, CORRELATION_KIND)
    assert [j.idempotency_key for j in jobs] == [f"complaint:{complaint.id}:correlation:v1"]
    assert jobs[0].status == "queued"

    async with auth_db() as s:  # finalize again is a no-op
        await finalize(s, complaint.id)
    assert len(await _jobs(auth_db, CORRELATION_KIND)) == 1


async def test_worker_groups_same_category_complaints_end_to_end_and_rerun_is_idempotent(client, auth_db, store):
    await submit(client)
    await submit(client)
    providers, embedder = FakeProviders(), FakeEmbedder()
    assert await _drain(auth_db, store, providers, embedder) == 4  # 2 pipeline + 2 correlation jobs

    first, second = await _complaints(auth_db)
    assert {j.status for j in await _jobs(auth_db) if j.kind in COMPLAINT_KINDS} == {"succeeded"}
    async with auth_db() as s:
        members = {m.complaint_id: m.incident_id for m in await s.scalars(
            select(IncidentComplaint).where(IncidentComplaint.removed_at.is_(None)))}
        cand = await s.scalar(select(CorrelationCandidate))
    assert set(members) == {first.id, second.id} and len(set(members.values())) == 1
    assert cand.status == "auto_approved" and not cand.cross_category
    assert await _count(auth_db, ComplaintEmbedding) == 2
    assert embedder.calls == 2  # one embedding per complaint, model never loaded
    totals = [await _count(auth_db, m) for m in GRAPH_TABLES]

    await _requeue_all(auth_db)  # rerun every job
    await _drain(auth_db, store, providers, embedder)
    assert [await _count(auth_db, m) for m in GRAPH_TABLES] == totals
    assert embedder.calls == 2  # unchanged text reuses the stored vector
    assert providers.calls == {"transcribe": 0, "vision": 2, "classify": 2}  # finished pipelines are no-ops


async def test_reprocess_versions_results_reuses_evidence_and_keeps_reference(client, auth_db, store):
    reference = (await submit(client)).json()["reference"]
    providers, embedder = FakeProviders(), FakeEmbedder()
    providers.script["classify"] = [MALFORMED]  # v1 classification fails
    await _drain(auth_db, store, providers, embedder)
    (before,) = await _complaints(auth_db)
    assert before.ai_status == "partial" and before.analysis_version == 1
    evidence_before = await _count(auth_db, Evidence)
    supervisor = await _user(auth_db, "sup@example.test", "supervisor")

    async with auth_db() as s:
        result = await reprocess_complaint(s, before.id, supervisor, "  Classifier outage resolved.  ")
    assert (result.reference, result.previous_version, result.analysis_version) == (reference, 1, 2)
    assert result.job_key == f"complaint:{before.id}:pipeline:v2" and result.status == "processing"
    (mid,) = await _complaints(auth_db)
    assert (mid.status, mid.ai_status, mid.analysis_version, mid.reference) == ("processing", "processing", 2, reference)

    async with auth_db() as s:  # an active job blocks a second request
        with pytest.raises(ConflictError):
            await reprocess_complaint(s, before.id, supervisor, "again")
        entry = await s.scalar(select(AuditLog).where(AuditLog.action_code == REPROCESS_ACTION))
    assert entry.actor_user_id == supervisor.id
    assert entry.detail["reason"] == "Classifier outage resolved."
    assert (entry.detail["from_version"], entry.detail["to_version"]) == (1, 2)

    await _drain(auth_db, store, providers, embedder)
    (after,) = await _complaints(auth_db)
    assert (after.status, after.ai_status, after.reference) == ("awaiting_review", "complete", reference)
    assert await _count(auth_db, Complaint) == 1 and await _count(auth_db, Evidence) == evidence_before
    assert providers.calls == {"transcribe": 0, "vision": 1, "classify": 2}  # only the failed step reran
    async with auth_db() as s:
        rows = sorted((a.kind, a.version, a.status) for a in await s.scalars(select(AIAnalysis)))
        history = [h.to_status for h in await s.scalars(
            select(ComplaintStatusHistory).order_by(ComplaintStatusHistory.created_at))]
        keys = sorted(":".join(j.idempotency_key.split(":")[2:]) for j in await s.scalars(select(ProcessingJob)))
    assert rows == [("classification", 1, "failed"), ("classification", 2, "ok"), ("vision", 1, "ok")]
    assert history == ["submitted", "processing", "awaiting_review", "processing", "awaiting_review"]
    assert keys == ["correlation:v1", "correlation:v2", "pipeline:v1", "pipeline:v2"]
    assert after.preliminary_categories[0] == {"domain": "water_supply", "confidence": 0.82}


async def test_reprocess_requires_role_and_reason(client, auth_db, store):
    await submit(client)
    await _drain(auth_db, store, FakeProviders(), FakeEmbedder())
    (complaint,) = await _complaints(auth_db)
    official = await _user(auth_db, "official@example.test", "official")
    admin = await _user(auth_db, "admin@example.test", "admin")
    async with auth_db() as s:
        with pytest.raises(ForbiddenError):
            await reprocess_complaint(s, complaint.id, official, "reason")
        with pytest.raises(AppValidationError):
            await reprocess_complaint(s, complaint.id, admin, "   ")
    assert (await _complaints(auth_db))[0].analysis_version == 1
    assert await _count(auth_db, AuditLog, AuditLog.action_code == REPROCESS_ACTION) == 0


async def test_reprocess_rate_limits_per_complaint_and_per_actor(client, auth_db, store, monkeypatch):
    monkeypatch.setattr(get_settings(), "REPROCESS_MAX_PER_HOUR", 1)
    await submit(client)
    await submit(client)
    await _drain(auth_db, store, FakeProviders(), FakeEmbedder())
    first, second = await _complaints(auth_db)
    sup = await _user(auth_db, "sup1@example.test", "supervisor")
    other = await _user(auth_db, "sup2@example.test", "supervisor")

    async with auth_db() as s:
        await reprocess_complaint(s, first.id, sup, "retry")
    await _settle_all(auth_db)  # no active job; only the limits apply now
    async with auth_db() as s:
        with pytest.raises(TooManyRequestsError) as per_complaint:
            await reprocess_complaint(s, first.id, other, "retry")
        with pytest.raises(TooManyRequestsError):
            await reprocess_complaint(s, second.id, sup, "retry")
        assert int(per_complaint.value.headers["Retry-After"]) > 0
        assert (await reprocess_complaint(s, second.id, other, "retry")).analysis_version == 2
    assert await _count(auth_db, AuditLog, AuditLog.action_code == REPROCESS_ACTION) == 2
