"""Durable jobs and the advisory AI pipeline with scripted fake providers."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select, update

from app.core.timeutil import utcnow
from app.intelligence.models import AIAnalysis
from app.modules.complaints.models import Complaint, ComplaintStatusHistory
from app.workers.jobs import claim_next, run_once
from app.workers.models import ProcessingJob
from tests.report_helpers import MALFORMED, RATE_LIMITED, FakeProviders, store, submit, wav_bytes  # noqa: F401


async def _complaint(factory):
    async with factory() as s:
        return await s.scalar(select(Complaint).execution_options(populate_existing=True))


async def _job(factory):
    async with factory() as s:
        return await s.scalar(select(ProcessingJob).where(ProcessingJob.kind == "complaint_pipeline")
                              .execution_options(populate_existing=True))


async def _make_due(factory):
    async with factory() as s:
        await s.execute(update(ProcessingJob).values(run_after=utcnow() - timedelta(seconds=1)))
        await s.commit()


async def test_full_pipeline_produces_advisory_results(client, auth_db, store):
    reference = (await submit(client, audio=wav_bytes(), language="ta")).json()["reference"]
    providers = FakeProviders()
    assert await run_once(auth_db, store, providers) is True
    complaint = await _complaint(auth_db)
    assert complaint.status == "awaiting_review" and complaint.ai_status == "complete"
    assert complaint.preliminary_categories[0] == {"domain": "water_supply", "confidence": 0.82}
    assert complaint.verification_flags["image_text_consistency"] == "consistent"
    async with auth_db() as s:
        history = [h.to_status for h in await s.scalars(select(ComplaintStatusHistory).order_by(ComplaintStatusHistory.created_at))]
        kinds = {a.kind: a.status for a in await s.scalars(select(AIAnalysis))}
    assert history == ["submitted", "processing", "awaiting_review"]
    assert kinds == {"transcription": "ok", "vision": "ok", "classification": "ok"}
    assert (await _job(auth_db)).status == "succeeded"
    assert await run_once(auth_db, store, providers) is True  # the correlation job finalize enqueued
    assert await run_once(auth_db, store, providers) is False  # nothing left
    detail = (await client.get(f"/api/v1/complaints/{reference}", headers={})).status_code
    assert detail == 404  # still private without a credential


async def test_retryable_failure_reschedules_and_retry_is_idempotent(client, auth_db, store):
    await submit(client, audio=wav_bytes())
    providers = FakeProviders()
    providers.script["vision"] = [RATE_LIMITED]
    await run_once(auth_db, store, providers)
    job = await _job(auth_db)
    assert job.status == "queued" and job.attempts == 1 and job.last_error_code == "provider_rate_limited"
    assert job.run_after.replace(tzinfo=None) > utcnow().replace(tzinfo=None)
    assert (await _complaint(auth_db)).status == "processing"
    assert await run_once(auth_db, store, providers) is False  # not due yet
    await _make_due(auth_db)
    await run_once(auth_db, store, providers)
    assert providers.calls["transcribe"] == 1  # ok step not repeated
    assert providers.calls["vision"] == 2
    assert (await _complaint(auth_db)).ai_status == "complete"


async def test_provider_outage_never_rejects_complaint(client, auth_db, store):
    await submit(client)
    providers = FakeProviders()
    providers.script["vision"] = [RATE_LIMITED] * 5
    providers.script["classify"] = [RATE_LIMITED] * 5
    for _ in range(3):
        await _make_due(auth_db)
        await run_once(auth_db, store, providers)
    complaint = await _complaint(auth_db)
    assert complaint.status == "awaiting_review" and complaint.ai_status == "unavailable"
    assert (await _job(auth_db)).status == "succeeded" and (await _job(auth_db)).attempts == 3
    assert providers.calls["vision"] == 3


async def test_malformed_output_fails_step_without_retry(client, auth_db, store):
    await submit(client)
    providers = FakeProviders()
    providers.script["classify"] = [MALFORMED]
    await run_once(auth_db, store, providers)
    complaint = await _complaint(auth_db)
    assert complaint.ai_status == "partial" and complaint.status == "awaiting_review"
    assert complaint.preliminary_categories == [{"domain": "water_supply", "confidence": 0.7}]
    async with auth_db() as s:
        failed = await s.scalar(select(AIAnalysis).where(AIAnalysis.kind == "classification"))
    assert failed.status == "failed" and failed.error_code == "malformed_output"


async def test_no_consent_skips_all_ai(client, auth_db, store):
    body = (await submit(client, ai_consent="false")).json()
    assert body["ai_processing"] == "not_requested"
    providers = FakeProviders()
    await run_once(auth_db, store, providers)
    assert providers.calls == {"transcribe": 0, "vision": 0, "classify": 0}
    complaint = await _complaint(auth_db)
    assert (complaint.ai_status, complaint.status) == ("skipped", "awaiting_review")


async def test_stale_lease_is_reclaimed_and_claims_are_exclusive(client, auth_db, store):
    await submit(client)
    async with auth_db() as s:
        first = await claim_next(s)
        assert first is not None
    async with auth_db() as s:
        assert await claim_next(s) is None  # leased
        await s.execute(update(ProcessingJob).values(lease_expires_at=utcnow() - timedelta(seconds=1)))
        await s.commit()
    async with auth_db() as s:
        reclaimed = await claim_next(s)
        assert reclaimed is not None and reclaimed.attempts == 2
