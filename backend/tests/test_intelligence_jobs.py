"""Incident intelligence storage, versioning and job enqueueing (Spec 07, task 2.1).

Isolated SQLite with synthetic complaints only. Covers migration 0008 content,
the Context_Fingerprint (Property 15), job idempotency (Property 16), every
enqueue call site (auto-grouping, approval, merge, split), the merged-incident
no-op and the worker placeholder that defers intelligence jobs until task 2.2.
"""

from __future__ import annotations

import asyncio
import importlib.util
import uuid
from datetime import timedelta
from io import StringIO
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from hypothesis import given, settings, strategies as st
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.timeutil import as_utc, utcnow
from app.intelligence.correlation.engine import correlate_complaint
from app.intelligence.reasoning.fingerprint import UNKNOWN_VERSION, context_fingerprint, incident_fingerprint
from app.intelligence.reasoning.models import IncidentIntelligence
from app.modules.incidents import repository as repo
from app.modules.incidents import service
from app.modules.incidents.models import Incident
from app.modules.users.models import User
from app.workers.jobs import run_once
from app.workers.models import ProcessingJob
from app.workers.queue import INTELLIGENCE_KIND, enqueue_incident_intelligence, intelligence_job_key
from tests.auth_helpers import create_user
from tests.test_correlation_engine import CFG, make, seed_incident
from tests.test_correlation_properties import _fresh_db
from tests.test_incidents_security import candidate as proposed_candidate

pytestmark = pytest.mark.usefixtures("patched_env")
BACKEND = Path(__file__).resolve().parent.parent
MIGRATION = BACKEND / "migrations" / "versions" / "0008_incident_intelligence.py"
REASON = "Synthetic intelligence job test reason."


async def admin_scope(factory) -> service.StaffScope:
    user_id = await create_user(factory, email=f"admin-{uuid.uuid4().hex[:8]}@example.test", role="admin",
                                password=None)
    async with factory() as s:
        return service.StaffScope(user=await s.get(User, user_id), department_code=None)


async def jobs_for(factory, incident_id) -> list[ProcessingJob]:
    async with factory() as s:
        return list(await s.scalars(select(ProcessingJob).where(ProcessingJob.incident_id == incident_id)
                                    .order_by(ProcessingJob.created_at)
                                    .execution_options(populate_existing=True)))


async def results_for(factory, incident_id) -> list[IncidentIntelligence]:
    async with factory() as s:
        return list(await s.scalars(select(IncidentIntelligence).where(IncidentIntelligence.incident_id == incident_id)
                                    .order_by(IncidentIntelligence.version)
                                    .execution_options(populate_existing=True)))


async def assert_queued_version(factory, incident_id, version: int) -> None:
    async with factory() as s:
        incident = await s.get(Incident, incident_id)
        assert incident.intelligence_version == version
    jobs = await jobs_for(factory, incident_id)
    assert [j.idempotency_key for j in jobs] == [intelligence_job_key(incident_id, v) for v in range(1, version + 1)]
    assert all(j.kind == INTELLIGENCE_KIND and j.complaint_id is None and j.status == "queued" for j in jobs)
    rows = await results_for(factory, incident_id)
    assert [r.version for r in rows] == list(range(1, version + 1))
    assert rows[-1].status == "pending" and not rows[-1].is_stale
    assert all(r.is_stale for r in rows[:-1])


# ------------------------------------------------------------------ #
# Migration 0008
# ------------------------------------------------------------------ #


def _alembic_config(output: StringIO) -> Config:
    config = Config(str(BACKEND / "alembic.ini"), output_buffer=output)
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    return config


def test_migration_0008_chain_and_content():
    spec = importlib.util.spec_from_file_location("migration_0008", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (module.revision, module.down_revision) == ("0008", "0007")
    assert module.RESULT_STATUSES == ("pending", "complete", "insufficient_evidence", "provider_failed",
                                      "failed", "superseded")
    source = MIGRATION.read_text(encoding="utf-8")
    assert "(complaint_id IS NULL) <> (incident_id IS NULL)" in source
    assert "RAISE EXCEPTION" in source and "WHERE incident_id IS NOT NULL" in source


@pytest.mark.parametrize("direction", ["upgrade", "downgrade"])
def test_migration_0008_offline_sql(monkeypatch, direction):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@localhost:5432/offline")
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", "")
    output = StringIO()
    config = _alembic_config(output)
    get_settings.cache_clear()
    try:
        if direction == "upgrade":
            command.upgrade(config, "0007:0008", sql=True)
        else:
            command.downgrade(config, "0008:0007", sql=True)
    finally:
        get_settings.cache_clear()
    sql = output.getvalue()
    if direction == "upgrade":
        assert "CREATE TABLE incident_intelligence" in sql
        assert "uq_incident_intelligence_incident_version" in sql
        assert "ALTER TABLE processing_jobs ALTER COLUMN complaint_id DROP NOT NULL" in sql
        assert "(complaint_id IS NULL) <> (incident_id IS NULL)" in sql
        assert "ON DELETE CASCADE" in sql
        assert "ADD COLUMN intelligence_version INTEGER DEFAULT '0' NOT NULL" in sql
        assert "VALUES ('0008')" in sql or "version_num='0008'" in sql
    else:
        # The guard runs before any DDL, so a refused downgrade changes nothing.
        guard = sql.index("RAISE EXCEPTION")
        assert guard < sql.index("DROP COLUMN incident_id") < sql.index("SET NOT NULL")
        assert "DROP TABLE incident_intelligence" in sql


async def test_job_target_check_rejects_none_and_both(auth_db):
    async with auth_db() as s:
        a = await make(s)
        incident = await seed_incident(s, [a])
    for complaint_id, incident_id in ((None, None), (a.id, incident.id)):
        async with auth_db() as s:
            s.add(ProcessingJob(kind=INTELLIGENCE_KIND, complaint_id=complaint_id, incident_id=incident_id,
                                idempotency_key=f"test:{uuid.uuid4()}"))
            with pytest.raises(IntegrityError):
                await s.flush()


# ------------------------------------------------------------------ #
# Enqueue helper
# ------------------------------------------------------------------ #


async def test_enqueue_increments_version_marks_older_stale_and_does_not_commit(auth_db):
    async with auth_db() as s:
        incident = await seed_incident(s, [await make(s)])
    async with auth_db() as s:
        inc = await s.get(Incident, incident.id)
        job = await enqueue_incident_intelligence(s, inc)
        assert job.idempotency_key == f"incident:{incident.id}:intelligence:v1"
        assert len(job.idempotency_key) <= 120
        await s.rollback()  # the caller owns the transaction
    assert await jobs_for(auth_db, incident.id) == [] and await results_for(auth_db, incident.id) == []

    for _ in range(2):
        async with auth_db() as s:
            await enqueue_incident_intelligence(s, await s.get(Incident, incident.id), trigger="reanalysis",
                                                reason="  r " * 200)
            await s.commit()
    await assert_queued_version(auth_db, incident.id, 2)
    rows = await results_for(auth_db, incident.id)
    assert all(r.trigger == "reanalysis" and len(r.request_reason) <= 500 for r in rows)


async def test_enqueue_is_a_noop_for_merged_and_missing_incidents(auth_db):
    async with auth_db() as s:
        target = await repo.create_incident(s, domains=["water_supply"])
        merged = await repo.create_incident(s, domains=["water_supply"])
        repo.mark_merged(merged, target)
        await s.commit()
    async with auth_db() as s:
        inc = await s.get(Incident, merged.id)
        assert await enqueue_incident_intelligence(s, inc) is None
        assert await enqueue_incident_intelligence(s, None) is None
        await s.commit()
    async with auth_db() as s:
        assert (await s.get(Incident, merged.id)).intelligence_version == 0
    assert await jobs_for(auth_db, merged.id) == [] and await results_for(auth_db, merged.id) == []


async def test_enqueue_with_a_stale_version_counter_creates_nothing(auth_db):
    async with auth_db() as s:
        incident = await seed_incident(s, [await make(s)])
    async with auth_db() as s:
        await enqueue_incident_intelligence(s, await s.get(Incident, incident.id))
        await s.commit()
    async with auth_db() as s:
        stale = await s.get(Incident, incident.id)
        stale.intelligence_version = 0  # a caller that read the counter before the first enqueue
        assert await enqueue_incident_intelligence(s, stale) is None
        await s.rollback()
    await assert_queued_version(auth_db, incident.id, 1)


# ------------------------------------------------------------------ #
# Call sites (Requirement 6.1)
# ------------------------------------------------------------------ #


async def test_auto_grouping_enqueues_once_and_rerun_adds_nothing(auth_db):
    async with auth_db() as s:
        a = await make(s)
        b = await make(s, east_m=20, hours=1)
        result = await correlate_complaint(s, b.id, config=CFG)
    assert result.auto_grouped == 1 and result.created_incident
    await assert_queued_version(auth_db, result.incident_id, 1)
    async with auth_db() as s:  # rerun: no membership change, no new version
        assert (await correlate_complaint(s, b.id, config=CFG)).auto_grouped == 0
    await assert_queued_version(auth_db, result.incident_id, 1)

    async with auth_db() as s:  # a third report joins the incident: version 2
        c = await make(s, east_m=10, hours=2)
        joined = await correlate_complaint(s, c.id, config=CFG)
    assert joined.auto_grouped == 1 and joined.incident_id == result.incident_id
    await assert_queued_version(auth_db, result.incident_id, 2)


async def test_proposal_without_grouping_enqueues_nothing(auth_db):
    async with auth_db() as s:
        await make(s)
        b = await make(s, east_m=20, hours=1, uncertain=True)  # uncertain category: proposal only
        result = await correlate_complaint(s, b.id, config=CFG)
        assert result.auto_grouped == 0
        assert await s.scalar(select(func.count()).select_from(ProcessingJob)
                              .where(ProcessingJob.kind == INTELLIGENCE_KIND)) == 0


async def test_approval_creating_an_incident_enqueues_version_one(auth_db):
    scope = await admin_scope(auth_db)
    async with auth_db() as s:
        a, b = await make(s), await make(s, east_m=15, hours=1)
    cand = await proposed_candidate(auth_db, b, a, ("water_supply", "water_supply"))
    async with auth_db() as s:
        _, incident, created = await service.approve_candidate(s, scope, cand.id, REASON)
    assert created
    await assert_queued_version(auth_db, incident.id, 1)
    assert (await results_for(auth_db, incident.id))[0].trigger == "membership_change"


async def test_approval_joining_an_existing_incident_marks_the_previous_result_stale(auth_db):
    scope = await admin_scope(auth_db)
    async with auth_db() as s:
        a, b = await make(s), await make(s, east_m=15, hours=1)
        incident = await seed_incident(s, [a])
    async with auth_db() as s:
        await enqueue_incident_intelligence(s, await s.get(Incident, incident.id), trigger="initial")
        await s.commit()
    cand = await proposed_candidate(auth_db, b, a, ("water_supply", "water_supply"))
    async with auth_db() as s:
        _, joined, created = await service.approve_candidate(s, scope, cand.id, REASON)
    assert not created and joined.id == incident.id
    await assert_queued_version(auth_db, incident.id, 2)


async def test_merge_enqueues_for_the_target_only(auth_db):
    scope = await admin_scope(auth_db)
    async with auth_db() as s:
        a, b, c = await make(s), await make(s, east_m=10), await make(s, east_m=20)
        source = await seed_incident(s, [a, b])
        target = await seed_incident(s, [c])
    async with auth_db() as s:  # the source has an earlier result that stays read-only
        await enqueue_incident_intelligence(s, await s.get(Incident, source.id), trigger="initial")
        await s.commit()
    async with auth_db() as s:
        await service.merge_incidents(s, scope, source.reference, target.reference, REASON)
    await assert_queued_version(auth_db, target.id, 1)
    async with auth_db() as s:
        assert (await s.get(Incident, source.id)).intelligence_version == 1
    assert [j.idempotency_key for j in await jobs_for(auth_db, source.id)] == [intelligence_job_key(source.id, 1)]


@pytest.mark.parametrize("mode", ["new_incident", "standalone"])
async def test_split_enqueues_for_original_and_new_incident(auth_db, mode):
    scope = await admin_scope(auth_db)
    async with auth_db() as s:
        a, b = await make(s), await make(s, east_m=10)
        incident = await seed_incident(s, [a, b])
    async with auth_db() as s:
        original, new, _ = await service.split_incident(s, scope, incident.reference, [b.reference], mode, REASON)
    await assert_queued_version(auth_db, original.id, 1)
    if mode == "new_incident":
        await assert_queued_version(auth_db, new.id, 1)
    else:
        assert new is None
    async with auth_db() as s:
        total = await s.scalar(select(func.count()).select_from(ProcessingJob)
                               .where(ProcessingJob.kind == INTELLIGENCE_KIND))
    assert total == (2 if mode == "new_incident" else 1)


async def test_failed_decision_rolls_back_the_enqueue(auth_db):
    """A split that fails validation leaves no job, no result row and no version bump."""
    from app.core.exceptions import AppValidationError

    scope = await admin_scope(auth_db)
    async with auth_db() as s:
        a = await make(s)
        incident = await seed_incident(s, [a])
    async with auth_db() as s:
        with pytest.raises(AppValidationError):  # the last member cannot be split off
            await service.split_incident(s, scope, incident.reference, [a.reference], "standalone", REASON)
    async with auth_db() as s:
        assert (await s.get(Incident, incident.id)).intelligence_version == 0
    assert await jobs_for(auth_db, incident.id) == []


# ------------------------------------------------------------------ #
# Worker (task 2.2 handler; detailed cases in test_intelligence_service.py)
# ------------------------------------------------------------------ #


async def test_worker_settles_intelligence_jobs_and_draining_terminates(auth_db):
    """A provider without `reason_incident` records provider_failed; the job settles, never spins."""
    async with auth_db() as s:
        incident = await seed_incident(s, [await make(s)])
    async with auth_db() as s:
        await enqueue_incident_intelligence(s, await s.get(Incident, incident.id))
        await s.commit()
    assert await run_once(auth_db, None, None) is True
    (job,) = await jobs_for(auth_db, incident.id)
    assert job.status == "succeeded"
    (row,) = await results_for(auth_db, incident.id)
    assert row.status in ("provider_failed", "insufficient_evidence")
    assert await run_once(auth_db, None, None) is False  # nothing eligible: draining terminates
    assert await run_once(auth_db, None, None, kinds=("complaint_pipeline",)) is False


# ------------------------------------------------------------------ #
# Property 15: Context fingerprint
# ------------------------------------------------------------------ #

member_lists = st.lists(st.tuples(st.uuids(), st.one_of(st.none(), st.integers(min_value=1, max_value=50))),
                        min_size=1, max_size=8, unique_by=lambda m: m[0])
versions = st.text(alphabet="abcdef0123456789:.+-", min_size=1, max_size=24)


# Feature: 07-root-cause-risk-priority, Property 15: Context fingerprint
# **Validates: Requirements 6.4**
@settings(max_examples=100, deadline=None)
@given(member_lists, st.randoms(use_true_random=False), versions, versions, st.uuids(), st.data())
def test_property_context_fingerprint(members, rnd, graph_v, knowledge_v, extra_id, data):
    base = context_fingerprint(members, graph_version=graph_v, knowledge_version=knowledge_v)
    assert len(base) == 64 and int(base, 16) >= 0
    shuffled = list(members)
    rnd.shuffle(shuffled)
    assert context_fingerprint(shuffled, graph_version=graph_v, knowledge_version=knowledge_v) == base
    # String ids and UUID ids are the same member.
    assert context_fingerprint([(str(i), v) for i, v in members], graph_version=graph_v,
                               knowledge_version=knowledge_v) == base

    if extra_id not in {m[0] for m in members}:
        added = [*members, (extra_id, 1)]
        assert context_fingerprint(added, graph_version=graph_v, knowledge_version=knowledge_v) != base
    if len(members) > 1:
        assert context_fingerprint(members[1:], graph_version=graph_v, knowledge_version=knowledge_v) != base

    index = data.draw(st.integers(min_value=0, max_value=len(members) - 1))
    cid, version = members[index]
    bumped = list(members)
    bumped[index] = (cid, (version or 0) + 1)
    assert context_fingerprint(bumped, graph_version=graph_v, knowledge_version=knowledge_v) != base

    assert context_fingerprint(members, graph_version=graph_v + "x", knowledge_version=knowledge_v) != base
    assert context_fingerprint(members, graph_version=graph_v, knowledge_version=knowledge_v + "x") != base


async def test_fingerprint_unknown_fallback_and_db_helper(auth_db):
    assert context_fingerprint([], graph_version=None, knowledge_version=None) == context_fingerprint(
        [], graph_version=UNKNOWN_VERSION, knowledge_version=UNKNOWN_VERSION)
    async with auth_db() as s:
        a, b = await make(s), await make(s, east_m=10)
        incident = await seed_incident(s, [a, b])
    async with auth_db() as s:
        got = await incident_fingerprint(s, incident.id, graph_version="1:abc", knowledge_version="i1")
        resolved = await incident_fingerprint(s, incident.id)  # lazy resolvers never raise
    expected = context_fingerprint([(a.id, a.analysis_version), (b.id, b.analysis_version)],
                                   graph_version="1:abc", knowledge_version="i1")
    assert got == expected and len(resolved) == 64


# ------------------------------------------------------------------ #
# Property 16: Job idempotency
# ------------------------------------------------------------------ #

job_ops = st.lists(st.one_of(
    st.just(("enqueue",)),
    st.tuples(st.just("replay"), st.integers(min_value=1, max_value=5)),  # stale counter read by a caller
    st.just(("work",)),  # the worker claims and (until 2.2) defers a job
), min_size=1, max_size=10)


# Feature: 07-root-cause-risk-priority, Property 16: Job idempotency
# **Validates: Requirements 6.2, 6.3**
@settings(max_examples=100, deadline=None)
@given(job_ops)
def test_property_job_idempotency(ops):
    async def scenario():
        engine, factory = await _fresh_db()
        try:
            async with factory() as s:
                incident = await repo.create_incident(s, domains=["water_supply"])
                await s.commit()
            expected = 0
            for op in ops:
                async with factory() as s:
                    inc = await s.get(Incident, incident.id)
                    if op[0] == "enqueue":
                        assert await enqueue_incident_intelligence(s, inc) is not None
                        expected += 1
                    elif op[0] == "replay":
                        if inc.intelligence_version:
                            inc.intelligence_version = max(0, inc.intelligence_version - op[1])
                            assert await enqueue_incident_intelligence(s, inc) is None
                            await s.rollback()
                            continue
                    else:
                        await s.close()
                        async with factory() as w:  # make every job eligible again, then run one
                            for job in await w.scalars(select(ProcessingJob)):
                                job.run_after = utcnow() - timedelta(seconds=1)
                            await w.commit()
                        await run_once(factory, None, None)
                        continue
                    await s.commit()
            async with factory() as s:
                inc = await s.get(Incident, incident.id)
                assert inc.intelligence_version == expected
                keys = list(await s.scalars(select(ProcessingJob.idempotency_key)
                                            .where(ProcessingJob.incident_id == incident.id)))
                rows = list(await s.scalars(select(IncidentIntelligence.version)
                                            .where(IncidentIntelligence.incident_id == incident.id)))
            assert sorted(keys) == sorted(intelligence_job_key(incident.id, v) for v in range(1, expected + 1))
            assert sorted(rows) == list(range(1, expected + 1))
        finally:
            await engine.dispose()

    asyncio.run(scenario())
