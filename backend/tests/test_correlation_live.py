"""Opt-in PostgreSQL checks for Spec 05 (Requirements 3.6, 6.2, 8.3, 8.4).

Skipped unless CIVICSTEIN_LIVE_DB=1. Requires migration 0005 (0006 for the
lifecycle and embedding-version checks) on the database in the configured
DATABASE_URL, which Settings loads in the usual way. Connection details are
never printed and the database is never reset or truncated.

Two isolation styles, both synthetic-only:

- Single-connection checks run inside one outer transaction that is always
  rolled back, so nothing is committed.
- Concurrency and row-lock checks need separate connections that see each
  other's committed rows. They commit clearly labelled synthetic rows
  (description prefix "SYNTHETIC LIVE TEST", offshore coordinates, 2001
  timestamps, users at example.invalid) and delete exactly those rows, by id,
  in a `finally` block.
"""

from __future__ import annotations

import asyncio
import math
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest

LIVE = os.environ.get("CIVICSTEIN_LIVE_DB") == "1"
SYNTHETIC = "SYNTHETIC LIVE TEST"


def _configured_url() -> str | None:
    """Resolve DATABASE_URL at import time, before the suite's isolated test
    environment replaces it. Returns None on any configuration problem."""
    if not LIVE:
        return None
    try:
        from app.core.config import Settings

        return Settings().database_url
    except Exception:  # noqa: BLE001  (never surface configuration values)
        return None


LIVE_URL = _configured_url()

pytestmark = pytest.mark.skipif(not LIVE, reason="Live database checks run only with CIVICSTEIN_LIVE_DB=1.")

# Offshore point and 2001 timestamps keep the synthetic rows away from any demo data.
BASE_LAT, BASE_LON = 12.5, 80.6
DIMS = 384
T0 = datetime(2001, 1, 1, 6, 0, tzinfo=timezone.utc)


def _lon(east_m: float) -> float:
    return BASE_LON + east_m / (111_320.0 * math.cos(math.radians(BASE_LAT)))


def _vec(k: int) -> str:
    v = ["0"] * DIMS
    v[k] = "1"
    return "[" + ",".join(v) + "]"


def _tag() -> str:
    return uuid.uuid4().hex[:6].upper().replace("0", "A").replace("1", "B")


async def _scalar(session, sql: str, params: dict | None = None):
    from sqlalchemy import text

    return await session.scalar(text(sql), params or {})


def _engine():
    if not LIVE_URL:
        pytest.fail("CIVICSTEIN_LIVE_DB=1 but DATABASE_URL could not be loaded from Settings.")
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    return create_async_engine(LIVE_URL, poolclass=NullPool, hide_parameters=True,
                               connect_args={"timeout": 10, "command_timeout": 60, "statement_cache_size": 0})


async def _revision(session) -> str | None:
    return await _scalar(session, "SELECT version_num FROM alembic_version")


async def _add_complaint(session, ref: str, *, lat: float | None, east_m: float | None, hours: float,
                         domain: str | None, k: int | None, confidence: float = 0.9):
    """Synthetic guest complaint (+ classification and embedding when given). Flushes, never commits."""
    from sqlalchemy import text

    from app.intelligence.correlation.engine import _extension_schema
    from app.intelligence.models import AIAnalysis
    from app.modules.complaints.models import Complaint

    # Guest rows must carry a binding digest (ck_complaints_guest_binding); a random
    # value suffices because no credential is ever issued for these synthetic rows.
    c = Complaint(reference=ref, submission_type="guest", tracking_binding=uuid.uuid4().hex + uuid.uuid4().hex,
                  description=f"{SYNTHETIC} {ref}. Not a real report.", status="awaiting_review",
                  latitude=None if east_m is None else lat, longitude=None if east_m is None else _lon(east_m),
                  gps_accuracy_m=5.0, received_at=T0 + timedelta(hours=hours), ai_status="complete",
                  preliminary_categories=[{"domain": domain, "confidence": confidence}] if domain else [])
    session.add(c)
    await session.flush()
    if domain:
        session.add(AIAnalysis(complaint_id=c.id, kind="classification", version=1, status="ok",
                               result={"candidates": [{"domain": domain, "confidence": confidence}],
                                       "uncertain": False}))
    if k is not None:
        vec = await _extension_schema(session, "vector")
        await session.execute(text(
            "INSERT INTO complaint_embeddings (id, complaint_id, analysis_version, model, dims, "
            f"embedding, text_sha256, source) VALUES (:id, :cid, 1, 'live-check', {DIMS}, "
            f"CAST(:v AS {vec}.vector({DIMS})), :sha, 'description')"),
            {"id": uuid.uuid4(), "cid": c.id, "v": _vec(k), "sha": "0" * 64})
    await session.flush()
    return c


async def _department_ids(session) -> dict[str, uuid.UUID]:
    from sqlalchemy import select

    from app.modules.departments.models import Department

    return {code: i for i, code in (await session.execute(select(Department.id, Department.code))).all()}


async def _cleanup(engine, *, complaint_ids, incident_ids=(), user_ids=()) -> dict[str, int]:
    """Delete only rows this test created, by id. Incidents found through memberships
    are deleted only if every membership (active or removed) is a synthetic complaint."""
    from sqlalchemy import text

    cids, users = list(complaint_ids), list(user_ids)
    async with engine.begin() as conn:
        incidents = set(incident_ids)
        if cids:
            incidents |= set((await conn.execute(text(
                "SELECT DISTINCT m.incident_id FROM incident_complaints m WHERE m.complaint_id = ANY(:c) "
                "AND NOT EXISTS (SELECT 1 FROM incident_complaints o WHERE o.incident_id = m.incident_id "
                "AND NOT (o.complaint_id = ANY(:c)))"), {"c": cids})).scalars())
        inc = list(incidents)
        refs = list((await conn.execute(text("SELECT reference FROM incidents WHERE id = ANY(:i)"),
                                        {"i": inc})).scalars())
        cands = [str(x) for x in (await conn.execute(text(
            "SELECT id FROM correlation_candidates WHERE complaint_id = ANY(:c) OR related_complaint_id = ANY(:c)"),
            {"c": cids})).scalars()]
        counts = {}
        counts["audit_logs"] = (await conn.execute(text(
            "DELETE FROM audit_logs WHERE (action_code LIKE 'incident.%' AND ("
            "detail->>'incident' = ANY(:r) OR detail->>'target_incident' = ANY(:r) "
            "OR detail->>'source_incident' = ANY(:r) OR detail->>'candidate_id' = ANY(:k))) "
            "OR actor_user_id = ANY(:u)"), {"r": refs, "k": cands, "u": users})).rowcount
        # Clear both lifecycle fields together (ck_incidents_merged_consistent) before deleting.
        await conn.execute(text("UPDATE incidents SET status = 'open', merged_into_id = NULL WHERE id = ANY(:i)"),
                           {"i": inc})
        counts["incidents"] = (await conn.execute(text("DELETE FROM incidents WHERE id = ANY(:i)"),
                                                  {"i": inc})).rowcount
        counts["complaints"] = (await conn.execute(text("DELETE FROM complaints WHERE id = ANY(:c)"),
                                                   {"c": cids})).rowcount
        counts["users"] = (await conn.execute(text("DELETE FROM users WHERE id = ANY(:u)"), {"u": users})).rowcount
    return counts


async def _committed_user(factory, role: str, department_id: uuid.UUID | None):
    from app.modules.users.models import User

    async with factory() as s:
        user = User(email=f"synthetic-live-test-{uuid.uuid4().hex[:12]}@example.invalid",
                    display_name=f"{SYNTHETIC} {role}", role=role, department_id=department_id, is_active=True)
        s.add(user)
        await s.commit()
        return user


def _sqlstate(exc: BaseException) -> str | None:
    """SQLSTATE of a DBAPIError raised through SQLAlchemy and asyncpg."""
    seen = exc
    for _ in range(4):
        code = getattr(seen, "sqlstate", None) or getattr(seen, "pgcode", None)
        if code:
            return code
        seen = getattr(seen, "orig", None) or getattr(seen, "__cause__", None)
        if seen is None:
            return None
    return None


# --------------------------------------------------------------------------- #
# 1. PostGIS, pgvector and the engine (rolled back)
# --------------------------------------------------------------------------- #


async def test_live_postgis_pgvector_and_engine_in_rolled_back_transaction():
    from sqlalchemy import func, select, text
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.intelligence.correlation.engine import _extension_schema, correlate_complaint, search_candidates
    from app.intelligence.correlation.scoring import ScoringConfig
    from app.modules import registry  # noqa: F401
    from app.modules.incidents.models import CorrelationCandidate, IncidentComplaint

    engine = _engine()
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            try:
                session = AsyncSession(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
                version = await _revision(session)
                if version is None or version < "0005":
                    pytest.skip("Migration 0005 has not been applied to the configured database.")

                extensions = set(await session.scalars(text(
                    "SELECT extname FROM pg_extension WHERE extname IN ('postgis', 'vector')")))
                assert extensions == {"postgis", "vector"}
                pg = await _extension_schema(session, "postgis")
                vec = await _extension_schema(session, "vector")
                generated = await _scalar(session, (
                    # attgenerated is the internal "char" type, which asyncpg returns as bytes.
                    "SELECT attgenerated::text FROM pg_attribute WHERE attrelid = 'complaints'::regclass "
                    "AND attname = 'location' AND NOT attisdropped"))
                assert generated == "s"
                index_def = await _scalar(session, (
                    "SELECT indexdef FROM pg_indexes WHERE tablename = 'complaints' "
                    "AND indexname = 'ix_complaints_location'"))
                assert index_def and "gist" in index_def.lower()
                vector_type = await _scalar(session, (
                    "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                    "WHERE attrelid = 'complaint_embeddings'::regclass AND attname = 'embedding'"))
                assert vector_type and vector_type.endswith("vector(384)")

                tag = _tag()
                a = await _add_complaint(session, f"CS-LIVE-{tag}1", lat=BASE_LAT, east_m=0.0, hours=0,
                                         domain="water_supply", k=0)
                b = await _add_complaint(session, f"CS-LIVE-{tag}2", lat=BASE_LAT, east_m=20.0, hours=1,
                                         domain="water_supply", k=0)
                far = await _add_complaint(session, f"CS-LIVE-{tag}3", lat=BASE_LAT, east_m=5_000.0, hours=1,
                                           domain="water_supply", k=1)
                nogps = await _add_complaint(session, f"CS-LIVE-{tag}4", lat=BASE_LAT, east_m=None, hours=1,
                                             domain="water_supply", k=0)

                # Generated geography column follows latitude/longitude (longitude first).
                x, y = (await session.execute(text(
                    f"SELECT {pg}.st_x(location::{pg}.geometry), {pg}.st_y(location::{pg}.geometry) "
                    "FROM complaints WHERE id = :id"), {"id": a.id})).one()
                assert abs(x - BASE_LON) < 1e-9 and abs(y - BASE_LAT) < 1e-9
                assert await _scalar(session, "SELECT location IS NULL FROM complaints WHERE id = :id",
                                     {"id": nogps.id}) is True
                metres = await _scalar(session, (
                    f"SELECT {pg}.st_distance(x.location, y.location) FROM complaints x, complaints y "
                    "WHERE x.id = :a AND y.id = :b"), {"a": a.id, "b": b.id})
                assert 18.0 < metres < 22.0

                cosine = await _scalar(session, (
                    f"SELECT x.embedding OPERATOR({vec}.<=>) y.embedding FROM complaint_embeddings x, "
                    "complaint_embeddings y WHERE x.complaint_id = :a AND y.complaint_id = :b"),
                    {"a": a.id, "b": far.id})
                assert abs(cosine - 1.0) < 1e-6  # orthogonal unit vectors

                cfg = ScoringConfig()
                found = await search_candidates(session, b, cfg)
                assert a.id in found and nogps.id in found  # spatial hit and semantic hit
                assert found.index(a.id) < found.index(nogps.id)

                result = await correlate_complaint(session, b.id, config=cfg, commit=False)
                assert result.status == "correlated" and result.auto_grouped == 1
                again = await correlate_complaint(session, b.id, config=cfg, commit=False)
                assert again.auto_grouped == 0
                pair = await session.scalar(select(CorrelationCandidate).where(
                    CorrelationCandidate.complaint_id == b.id, CorrelationCandidate.related_complaint_id == a.id))
                assert pair.status == "auto_approved" and pair.distance_m is not None
                assert await session.scalar(select(func.count()).select_from(CorrelationCandidate).where(
                    CorrelationCandidate.complaint_id == b.id)) == len(again.candidate_ids)
                for cid in (a.id, b.id):
                    assert await session.scalar(select(func.count()).select_from(IncidentComplaint).where(
                        IncidentComplaint.complaint_id == cid, IncidentComplaint.removed_at.is_(None))) == 1

                # Embedding versions (Requirements 1.2, 1.6).
                if version >= "0006":
                    keys = set(await session.scalars(text(
                        "SELECT conname FROM pg_constraint WHERE conrelid = 'complaint_embeddings'::regclass "
                        "AND contype = 'u'")))
                    assert keys == {"uq_complaint_embeddings_complaint_version"}
                nogps.analysis_version = 2  # reprocessed; only its v1 embedding exists
                await session.flush()
                assert nogps.id not in await search_candidates(session, b, cfg)
                if version >= "0006":
                    insert_v2 = text(
                        "INSERT INTO complaint_embeddings (id, complaint_id, analysis_version, model, dims, "
                        f"embedding, text_sha256, source) VALUES (:id, :cid, 2, 'live-check', {DIMS}, "
                        f"CAST(:v AS {vec}.vector({DIMS})), :sha, 'description')")
                    params = {"cid": nogps.id, "v": _vec(0), "sha": "0" * 64}
                    await session.execute(insert_v2, {"id": uuid.uuid4(), **params})  # v1 row is retained
                    assert await _scalar(session, "SELECT count(*) FROM complaint_embeddings WHERE complaint_id = :c",
                                         {"c": nogps.id}) == 2
                    assert nogps.id in await search_candidates(session, b, cfg)  # current version is searched
                    with pytest.raises(IntegrityError):
                        async with session.begin_nested():
                            await session.execute(insert_v2, {"id": uuid.uuid4(), **params})
                await session.close()
            finally:
                await outer.rollback()  # always: nothing from this test persists
    finally:
        await engine.dispose()


# --------------------------------------------------------------------------- #
# 2. Department-scope JSON-path filters and merged exclusion (rolled back)
# --------------------------------------------------------------------------- #


async def test_live_scope_filters_and_merged_exclusion_in_rolled_back_transaction():
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.core.exceptions import NotFoundError
    from app.intelligence.correlation.engine import _nearby_incidents
    from app.intelligence.correlation.rules import RULES_VERSION
    from app.intelligence.correlation.scoring import ENGINE_VERSION, ScoringConfig
    from app.modules import registry  # noqa: F401
    from app.modules.incidents import service
    from app.modules.incidents.models import CorrelationCandidate, Incident, IncidentComplaint
    from app.modules.incidents.repository import new_incident_reference
    from app.modules.users.models import User

    engine = _engine()
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            try:
                session = AsyncSession(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
                version = await _revision(session)
                if version is None or version < "0006":
                    pytest.skip("Migration 0006 has not been applied to the configured database.")
                depts = await _department_ids(session)
                # In-memory staff users: the read functions never write them; staff_scope
                # resolves the department code from the real departments table.
                users = {
                    "roads_official": User(id=uuid.uuid4(), role="official", department_id=depts["roads"]),
                    "water_official": User(id=uuid.uuid4(), role="official", department_id=depts["water_supply"]),
                    "drainage_supervisor": User(id=uuid.uuid4(), role="supervisor", department_id=depts["drainage"]),
                    "admin": User(id=uuid.uuid4(), role="admin", department_id=None),
                }
                scopes = {k: await service.staff_scope(session, u) for k, u in users.items()}
                assert scopes["roads_official"].department_code == "roads"

                async def counts():
                    return {k: await service.overview(session, s) for k, s in scopes.items()}

                before = await counts()

                tag = _tag()
                n = iter(range(100))

                async def complaint(lat_off: float = 0.0):
                    return await _add_complaint(session, f"CS-LIVE-{tag}{next(n):02d}", lat=BASE_LAT + lat_off,
                                                east_m=0.0, hours=48, domain="water_supply", k=None)

                async def incident(domains, members, *, status="open", merged_into=None):
                    inc = Incident(reference=new_incident_reference(T0), status=status, domains=domains,
                                   primary_domain=domains[0], title=f"{SYNTHETIC} incident",
                                   centroid_latitude=BASE_LAT, centroid_longitude=BASE_LON,
                                   merged_into_id=merged_into.id if merged_into else None,
                                   created_by_type="system", created_at=T0, updated_at=T0)
                    session.add(inc)
                    await session.flush()
                    for c in members:
                        session.add(IncidentComplaint(incident_id=inc.id, complaint_id=c.id, source="seed"))
                    await session.flush()
                    return inc

                i_water = await incident(["water_supply"], [await complaint()])
                i_roads = await incident(["roads"], [await complaint()])
                i_drain = await incident(["drainage"], [await complaint()])
                i_cross = await incident(["roads", "water_supply"], [await complaint(), await complaint()])
                # A merged incident never holds active members (Requirement 4.6). One is
                # inserted here deliberately so the status filter is exercised on its own.
                i_merged = await incident(["water_supply"], [await complaint()], status="merged", merged_into=i_water)
                incidents = {"water": i_water, "roads": i_roads, "drain": i_drain, "cross": i_cross,
                             "merged": i_merged}

                async def candidate(best, cross: bool):
                    a, b = await complaint(), await complaint()
                    c = CorrelationCandidate(
                        complaint_id=b.id, related_complaint_id=a.id, engine_version=ENGINE_VERSION,
                        rules_version=RULES_VERSION, total_score=0.6, missing=[], eligible=True,
                        auto_eligible=False, cross_category=cross, status="proposed",
                        components={"_meta": {"best_domains": best, "note": SYNTHETIC}})
                    session.add(c)
                    await session.flush()
                    return c

                cands = {
                    "water": await candidate(["water_supply", "water_supply"], False),
                    "roads": await candidate(["roads", "roads"], False),
                    "drain": await candidate(["drainage", "drainage"], False),
                    "cross": await candidate(["water_supply", "roads"], True),
                    "none": await candidate(None, False),
                }
                our_refs = {i.reference: k for k, i in incidents.items()}
                our_cands = {c.id: k for k, c in cands.items()}

                async def visible_incidents(scope_key, status="open", domain=None):
                    rows, total = await service.list_incidents(session, scopes[scope_key], status=status,
                                                               domain=domain, page=1, page_size=1000)
                    assert total == len(rows)
                    return {our_refs[r.reference] for r in rows if r.reference in our_refs}

                async def visible_candidates(scope_key, **kw):
                    rows, total = await service.list_candidates(
                        session, scopes[scope_key], status=kw.get("status", "proposed"),
                        cross_category=kw.get("cross_category"), domain=kw.get("domain"), page=1, page_size=1000)
                    assert total == len(rows)
                    return {our_cands[r.id] for r in rows if r.id in our_cands}

                expected_incidents = {
                    "roads_official": {"roads", "cross"},
                    "water_official": {"water", "cross"},
                    "drainage_supervisor": {"drain"},
                    "admin": {"water", "roads", "drain", "cross"},
                }
                expected_candidates = {
                    "roads_official": {"roads", "cross"},
                    "water_official": {"water", "cross"},
                    "drainage_supervisor": {"drain"},
                    "admin": {"water", "roads", "drain", "cross", "none"},
                }
                for key in scopes:
                    assert await visible_incidents(key) == expected_incidents[key], key
                    assert await visible_candidates(key) == expected_candidates[key], key

                # Merged incidents: excluded by default, listed only on request, still scoped.
                assert await visible_incidents("water_official", status="merged") == {"merged"}
                assert await visible_incidents("water_official", status="all") == {"water", "cross", "merged"}
                assert await visible_incidents("roads_official", status="merged") == set()
                assert await visible_incidents("admin", status="merged") == {"merged"}

                # Explicit domain filters use the same JSON paths.
                assert await visible_incidents("admin", domain="roads") == {"roads", "cross"}
                assert await visible_incidents("water_official", domain="roads") == {"cross"}
                assert await visible_candidates("admin", domain="roads") == {"roads", "cross"}
                assert await visible_candidates("admin", cross_category=True) == {"cross"}
                assert await visible_candidates("water_official", cross_category=False) == {"water"}

                # Single-resource reads: out of scope looks absent (404).
                assert (await service.get_incident(session, scopes["roads_official"], i_cross.reference)).id == i_cross.id
                with pytest.raises(NotFoundError):
                    await service.get_incident(session, scopes["roads_official"], i_water.reference)
                with pytest.raises(NotFoundError):
                    await service.incident_detail(session, scopes["drainage_supervisor"], i_roads.reference)
                assert (await service.candidate_detail(session, scopes["roads_official"], cands["cross"].id)).id \
                    == cands["cross"].id
                for key, cand in (("roads_official", "water"), ("water_official", "drain"),
                                  ("drainage_supervisor", "cross"), ("water_official", "none")):
                    with pytest.raises(NotFoundError):
                        await service.candidate_detail(session, scopes[key], cands[cand].id)
                assert (await service.candidate_detail(session, scopes["admin"], cands["none"].id)).id \
                    == cands["none"].id

                # Overview deltas: merged incident and its (deliberate) active member are not counted.
                after = await counts()
                expected_overview = {  # (incidents, members, proposals, cross proposals)
                    "roads_official": (2, 3, 2, 1),
                    "water_official": (2, 3, 2, 1),
                    "drainage_supervisor": (1, 1, 1, 0),
                    "admin": (4, 5, 5, 1),
                }
                for key, (inc_n, mem_n, prop_n, cross_n) in expected_overview.items():
                    b, a = before[key], after[key]
                    assert a.active_incidents - b.active_incidents == inc_n, key
                    assert a.complaints_in_active_incidents - b.complaints_in_active_incidents == mem_n, key
                    assert a.pending_proposals - b.pending_proposals == prop_n, key
                    assert a.pending_cross_category - b.pending_cross_category == cross_n, key

                # History signal: the merged incident at the same place is never counted.
                probe = await complaint()
                nearby = {i.id for i in await _nearby_incidents(session, probe, ScoringConfig())}
                assert i_water.id in nearby and i_merged.id not in nearby

                # The consistency check rejects a merged incident without a target, on PostgreSQL.
                from sqlalchemy.exc import IntegrityError

                with pytest.raises(IntegrityError):
                    async with session.begin_nested():
                        await session.execute(text("UPDATE incidents SET merged_into_id = NULL WHERE id = :i"),
                                              {"i": i_merged.id})
                await session.close()
            finally:
                await outer.rollback()
    finally:
        await engine.dispose()


# --------------------------------------------------------------------------- #
# 3. Concurrency and row locks (separate connections, committed synthetic rows)
# --------------------------------------------------------------------------- #


async def _require_0006(factory) -> None:
    async with factory() as s:
        version = await _revision(s)
    if version is None or version < "0006":
        pytest.skip("Migration 0006 has not been applied to the configured database.")


async def _wait_blocked(tasks, seconds: float = 1.5) -> None:
    """Give the tasks time to reach the lock; they must still be waiting."""
    await asyncio.sleep(seconds)
    assert not any(t.done() for t in tasks), [t.exception() for t in tasks if t.done()]


async def test_live_concurrent_approval_serializes_on_candidate_row_lock():
    from sqlalchemy import func, select
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.core.exceptions import ConflictError
    from app.intelligence.correlation.rules import RULES_VERSION
    from app.intelligence.correlation.scoring import ENGINE_VERSION
    from app.modules import registry  # noqa: F401
    from app.modules.incidents import service
    from app.modules.incidents.models import CorrelationCandidate, IncidentComplaint, IncidentEvent

    engine = _engine()
    factory = async_sessionmaker(engine, expire_on_commit=False)
    complaint_ids: list[uuid.UUID] = []
    user_ids: list[uuid.UUID] = []
    try:
        await _require_0006(factory)
        async with factory() as s:
            depts = await _department_ids(s)
        user = await _committed_user(factory, "official", depts["water_supply"])
        user_ids.append(user.id)
        tag = _tag()
        async with factory() as s:
            a = await _add_complaint(s, f"CS-LIVE-{tag}A1", lat=BASE_LAT + 0.10, east_m=0.0, hours=100,
                                     domain="water_supply", k=None)
            b = await _add_complaint(s, f"CS-LIVE-{tag}A2", lat=BASE_LAT + 0.10, east_m=20.0, hours=101,
                                     domain="water_supply", k=None)
            complaint_ids += [a.id, b.id]
            cand = CorrelationCandidate(
                complaint_id=b.id, related_complaint_id=a.id, engine_version=ENGINE_VERSION,
                rules_version=RULES_VERSION, total_score=0.7, missing=[], eligible=True, auto_eligible=False,
                cross_category=False, status="proposed",
                components={"_meta": {"best_domains": ["water_supply", "water_supply"], "note": SYNTHETIC}})
            s.add(cand)
            await s.commit()

        async def approve(label: str):
            async with factory() as s:
                scope = await service.staff_scope(s, user)
                return await service.approve_candidate(s, scope, cand.id, f"{SYNTHETIC} approval {label}")

        # Hold the candidate row lock so both approvals provably overlap and wait.
        async with factory() as holder:
            await holder.scalar(select(CorrelationCandidate.id).where(CorrelationCandidate.id == cand.id)
                                .with_for_update())
            tasks = [asyncio.create_task(approve("one")), asyncio.create_task(approve("two"))]
            await _wait_blocked(tasks)
            await holder.rollback()
        results = await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 60)
        ok = [r for r in results if not isinstance(r, BaseException)]
        conflicts = [r for r in results if isinstance(r, ConflictError)]
        print(f"\n[approve] outcomes: {[type(r).__name__ for r in results]}")
        assert len(ok) == 1 and len(conflicts) == 1, results
        assert conflicts[0].status_code == 409

        async with factory() as s:
            assert await s.scalar(select(CorrelationCandidate.status).where(CorrelationCandidate.id == cand.id)) \
                == "approved"
            active = list(await s.scalars(select(IncidentComplaint).where(
                IncidentComplaint.complaint_id.in_([a.id, b.id]), IncidentComplaint.removed_at.is_(None))))
            assert len(active) == 2 and len({m.incident_id for m in active}) == 1
            assert await s.scalar(select(func.count()).select_from(IncidentEvent).where(
                IncidentEvent.candidate_id == cand.id, IncidentEvent.event_type == "approved")) == 1
    finally:
        print(f"[approve] cleanup: {await _cleanup(engine, complaint_ids=complaint_ids, user_ids=user_ids)}")
        await engine.dispose()


async def test_live_concurrent_correlation_of_related_complaints_has_no_duplicates():
    from sqlalchemy import and_, func, or_, select, text
    from sqlalchemy.exc import DBAPIError
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.intelligence.correlation.engine import CorrelationConflictError, correlate_complaint
    from app.intelligence.correlation.scoring import ScoringConfig
    from app.modules import registry  # noqa: F401
    from app.modules.incidents.models import CorrelationCandidate, IncidentComplaint, IncidentEvent

    engine = _engine()
    factory = async_sessionmaker(engine, expire_on_commit=False)
    complaint_ids: list[uuid.UUID] = []
    try:
        await _require_0006(factory)
        tag = _tag()
        async with factory() as s:
            a = await _add_complaint(s, f"CS-LIVE-{tag}B1", lat=BASE_LAT + 0.20, east_m=0.0, hours=200,
                                     domain="water_supply", k=0)
            b = await _add_complaint(s, f"CS-LIVE-{tag}B2", lat=BASE_LAT + 0.20, east_m=20.0, hours=201,
                                     domain="water_supply", k=0)
            complaint_ids += [a.id, b.id]
            await s.commit()
        cfg = ScoringConfig()
        log: list[str] = []

        async def run(cid: uuid.UUID, label: str):
            # The worker retries a failed correlation job; mirror that with bounded attempts.
            for attempt in range(1, 4):
                async with factory() as s:
                    try:
                        await s.execute(text("SET lock_timeout = '20s'"))
                        result = await correlate_complaint(s, cid, config=cfg)
                        log.append(f"{label} attempt {attempt}: ok auto_grouped={result.auto_grouped}")
                        return result
                    except (CorrelationConflictError, DBAPIError) as exc:
                        await s.rollback()
                        log.append(f"{label} attempt {attempt}: {type(exc).__name__} "
                                   f"sqlstate={_sqlstate(exc)}")
            raise AssertionError(f"{label} did not succeed in 3 attempts")

        results = await asyncio.wait_for(asyncio.gather(run(a.id, "a"), run(b.id, "b"),
                                                        return_exceptions=True), 120)
        print("\n[correlate] " + "; ".join(log))
        assert not [r for r in results if isinstance(r, BaseException)], results

        async with factory() as s:
            pair = or_(and_(CorrelationCandidate.complaint_id == a.id, CorrelationCandidate.related_complaint_id == b.id),
                       and_(CorrelationCandidate.complaint_id == b.id, CorrelationCandidate.related_complaint_id == a.id))
            candidates = list(await s.scalars(select(CorrelationCandidate).where(pair)))
            print(f"[correlate] candidates for the pair: {[(c.status, c.complaint_id == a.id) for c in candidates]}")
            assert len(candidates) == 1  # one row per unordered pair and engine version
            active = list(await s.scalars(select(IncidentComplaint).where(
                IncidentComplaint.complaint_id.in_([a.id, b.id]), IncidentComplaint.removed_at.is_(None))))
            assert len(active) == 2 and len({m.incident_id for m in active}) == 1
            assert await s.scalar(select(func.count()).select_from(IncidentEvent).where(
                IncidentEvent.incident_id == active[0].incident_id, IncidentEvent.event_type == "auto_grouped")) == 1
            # Rerunning both is idempotent.
        for cid in (a.id, b.id):
            async with factory() as s:
                assert (await correlate_complaint(s, cid, config=cfg)).auto_grouped == 0
        async with factory() as s:
            assert await s.scalar(select(func.count()).select_from(CorrelationCandidate).where(pair)) == 1
    finally:
        print(f"[correlate] cleanup: {await _cleanup(engine, complaint_ids=complaint_ids)}")
        await engine.dispose()


async def test_live_incident_row_lock_blocks_second_locker_and_serializes_merges():
    from sqlalchemy import func, select, text
    from sqlalchemy.exc import DBAPIError
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.core.exceptions import ConflictError
    from app.modules import registry  # noqa: F401
    from app.modules.incidents import repository as repo
    from app.modules.incidents import service
    from app.modules.incidents.models import Incident, IncidentComplaint

    engine = _engine()
    factory = async_sessionmaker(engine, expire_on_commit=False)
    complaint_ids: list[uuid.UUID] = []
    incident_ids: list[uuid.UUID] = []
    user_ids: list[uuid.UUID] = []
    try:
        await _require_0006(factory)
        async with factory() as s:
            depts = await _department_ids(s)
        user = await _committed_user(factory, "supervisor", depts["water_supply"])
        user_ids.append(user.id)
        tag = _tag()
        async with factory() as s:
            made = []
            for i in range(2):
                c = await _add_complaint(s, f"CS-LIVE-{tag}C{i}", lat=BASE_LAT + 0.30, east_m=30.0 * i,
                                         hours=300 + i, domain="water_supply", k=None)
                complaint_ids.append(c.id)
                inc = Incident(reference=repo.new_incident_reference(T0), status="open", domains=["water_supply"],
                               primary_domain="water_supply", title=f"{SYNTHETIC} incident",
                               centroid_latitude=c.latitude, centroid_longitude=c.longitude,
                               created_by_type="system", created_at=T0, updated_at=T0)
                s.add(inc)
                await s.flush()
                incident_ids.append(inc.id)
                s.add(IncidentComplaint(incident_id=inc.id, complaint_id=c.id, source="seed"))
                made.append(inc)
            await s.commit()
        x, y = made

        # (1) FOR UPDATE held by one session blocks a second locker (lock_timeout and NOWAIT).
        async with factory() as first, factory() as second:
            assert (await repo.lock_incident(first, x.id)).id == x.id
            await second.execute(text("SET LOCAL lock_timeout = '300ms'"))
            with pytest.raises(DBAPIError) as waited:
                await repo.lock_incident(second, x.id)
            assert _sqlstate(waited.value) == "55P03", _sqlstate(waited.value)  # lock_not_available
            await second.rollback()
            with pytest.raises(DBAPIError) as nowait:
                await second.scalar(select(Incident.id).where(Incident.id == x.id).with_for_update(nowait=True))
            assert _sqlstate(nowait.value) == "55P03"
            await second.rollback()
            await first.rollback()  # release
            assert (await repo.lock_incident(second, x.id)).id == x.id  # free again
            await second.rollback()
        print("\n[lock] second locker blocked: lock_timeout and NOWAIT both raised 55P03; free after release")

        # (2) Opposite merges at the same time: exactly one wins, the other gets 409.
        async def merge(src, dst, label):
            async with factory() as s:
                scope = await service.staff_scope(s, user)
                return await service.merge_incidents(s, scope, src.reference, dst.reference,
                                                     f"{SYNTHETIC} merge {label}")

        async with factory() as holder:
            for iid in sorted((x.id, y.id), key=str):
                await repo.lock_incident(holder, iid)
            tasks = [asyncio.create_task(merge(x, y, "x->y")), asyncio.create_task(merge(y, x, "y->x"))]
            await _wait_blocked(tasks)
            await holder.rollback()
        results = await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 60)
        print(f"[merge] outcomes: {[type(r).__name__ for r in results]}")
        ok = [r for r in results if not isinstance(r, BaseException)]
        assert len(ok) == 1 and sum(isinstance(r, ConflictError) for r in results) == 1, results
        source, target, moved = ok[0]
        assert len(moved) == 1

        async with factory() as s:
            rows = {i.id: i for i in await s.scalars(select(Incident).where(Incident.id.in_([x.id, y.id])))}
            assert rows[source.id].status == "merged" and rows[source.id].merged_into_id == target.id
            assert rows[target.id].status == "open" and rows[target.id].merged_into_id is None

            async def active(iid):
                return await s.scalar(select(func.count()).select_from(IncidentComplaint).where(
                    IncidentComplaint.incident_id == iid, IncidentComplaint.removed_at.is_(None)))

            assert await active(source.id) == 0 and await active(target.id) == 2
    finally:
        print(f"[lock/merge] cleanup: {await _cleanup(engine, complaint_ids=complaint_ids, incident_ids=incident_ids, user_ids=user_ids)}")
        await engine.dispose()
