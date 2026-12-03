"""Correlation engine on isolated SQLite (Spec 05, Requirements 3.1-3.7).

All complaints are synthetic. Stored embeddings are deterministic unit vectors
inserted directly, so these tests do not depend on the embedding model.
"""

from __future__ import annotations

import itertools
import math
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.intelligence.correlation.engine import correlate_complaint
from app.intelligence.correlation.scoring import ENGINE_VERSION, ScoringConfig
from app.intelligence.models import AIAnalysis, ComplaintEmbedding
from app.modules.audit.models import AuditLog
from app.modules.complaints.models import Complaint
from app.modules.incidents import repository as repo
from app.modules.incidents.models import CorrelationCandidate, Incident, IncidentComplaint, IncidentEvent

BASE_LAT, BASE_LON = 13.0827, 80.2707
T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
DIMS = 384
DESCRIPTIONS = {
    "water_supply": "Water leaking from a burst pipe.",
    "roads": "Large pothole on the road.",
    "streetlights": "Streetlight not working at night.",
    "drainage": "Drain overflowing and waterlogging on the street.",
}
_seq = itertools.count(1)
CFG = ScoringConfig()


def vec(k: int) -> list[float]:
    v = [0.0] * DIMS
    v[k] = 1.0
    return v


async def make(session, *, east_m: float = 0.0, hours: float = 0.0, domain: str = "water_supply",
               conf: float = 0.9, vector: int | None = 0, accuracy: float = 5.0,
               uncertain: bool = False, candidates: list[dict] | None = None) -> Complaint:
    n = next(_seq)
    lon = BASE_LON + east_m / (111_320.0 * math.cos(math.radians(BASE_LAT)))
    c = Complaint(reference=f"CS-2026-T{n:07d}", submission_type="citizen", description=DESCRIPTIONS[domain],
                  status="awaiting_review", latitude=BASE_LAT, longitude=lon, gps_accuracy_m=accuracy,
                  received_at=T0 + timedelta(hours=hours), ai_status="complete")
    session.add(c)
    await session.flush()
    session.add(AIAnalysis(complaint_id=c.id, kind="classification", version=1, status="ok",
                           result={"candidates": candidates if candidates is not None
                                   else [{"domain": domain, "confidence": conf}],
                                   "uncertain": uncertain}))
    if vector is not None:
        session.add(ComplaintEmbedding(complaint_id=c.id, analysis_version=1, model="test-fixed-vectors",
                                       dims=DIMS, embedding=vec(vector), text_sha256="0" * 64, source="description"))
    await session.commit()
    return c


async def count(session, model, *where) -> int:
    return await session.scalar(select(func.count()).select_from(model).where(*where))


async def active(session, complaint_id):
    return await repo.active_membership(session, complaint_id)


async def candidate(session, new_id, related_id) -> CorrelationCandidate:
    return await session.scalar(select(CorrelationCandidate).where(
        CorrelationCandidate.complaint_id == new_id, CorrelationCandidate.related_complaint_id == related_id))


async def seed_incident(session, members: list[Complaint], domain: str = "water_supply") -> Incident:
    incident = await repo.create_incident(session, domains=[domain])
    for m in members:
        await repo.add_membership(session, incident_id=incident.id, complaint_id=m.id, source="seed", reason="test seed")
    await session.commit()
    return incident


async def test_same_category_strong_pair_auto_groups_with_event_and_audit(auth_db):
    async with auth_db() as s:
        a = await make(s)
        b = await make(s, east_m=20, hours=1)
        result = await correlate_complaint(s, b.id, config=CFG)

        assert result.auto_grouped == 1 and result.created_incident
        cand = await candidate(s, b.id, a.id)
        assert cand.status == "auto_approved" and cand.auto_eligible and not cand.cross_category
        assert cand.engine_version == ENGINE_VERSION and cand.decided_by_user_id is None
        assert set(cand.components) >= {"spatial", "dependency", "semantic", "temporal", "history", "_meta"}
        ma, mb = await active(s, a.id), await active(s, b.id)
        assert ma.incident_id == mb.incident_id == result.incident_id
        assert (ma.source, mb.source) == ("seed", "auto")
        incident = await s.get(Incident, result.incident_id)
        assert incident.reference.startswith("INC-2026-") and len(incident.reference) == 17
        assert incident.domains == ["water_supply"] and incident.centroid_latitude is not None
        events = list(await s.scalars(select(IncidentEvent.event_type).where(IncidentEvent.incident_id == incident.id)))
        assert sorted(events) == ["auto_grouped", "created"]
        assert await count(s, AuditLog, AuditLog.action_code == "incident.auto_grouped") == 1


async def test_cross_category_pair_is_only_proposed(auth_db):
    async with auth_db() as s:
        a = await make(s, domain="water_supply")
        b = await make(s, east_m=15, hours=1, domain="roads")
        result = await correlate_complaint(s, b.id, config=CFG)

        cand = await candidate(s, b.id, a.id)
        assert cand.status == "proposed" and cand.eligible
        assert cand.cross_category and not cand.auto_eligible
        assert result.auto_grouped == 0 and result.proposed == 1
        assert await active(s, a.id) is None and await active(s, b.id) is None
        assert await count(s, Incident) == 0


async def test_proximity_only_pair_is_never_proposed(auth_db):
    async with auth_db() as s:
        a = await make(s, domain="water_supply", vector=0)
        b = await make(s, east_m=5, hours=1, domain="streetlights", vector=1)  # no rule, unrelated text
        await correlate_complaint(s, b.id, config=CFG)

        cand = await candidate(s, b.id, a.id)
        assert cand is not None and cand.status == "not_eligible" and not cand.eligible
        assert cand.components["dependency"]["score"] == 0
        assert await count(s, Incident) == 0


async def test_similar_text_far_away_is_never_proposed(auth_db):
    async with auth_db() as s:
        a = await make(s, vector=0)
        b = await make(s, east_m=5_000, hours=1, vector=0)  # identical text, 5 km away
        await correlate_complaint(s, b.id, config=CFG)

        cand = await candidate(s, b.id, a.id)  # found by the semantic search only
        assert cand is not None and cand.status == "not_eligible"
        assert cand.components["spatial"]["score"] == 0 and cand.components["semantic"]["score"] == 1
        assert await count(s, IncidentComplaint) == 0


async def test_rerun_is_idempotent(auth_db):
    async with auth_db() as s:
        a = await make(s)
        b = await make(s, east_m=20, hours=1)
        c = await make(s, east_m=10, hours=2, domain="roads")
        for _ in range(3):
            await correlate_complaint(s, b.id, config=CFG)
            await correlate_complaint(s, c.id, config=CFG)
        totals = [await count(s, m) for m in (CorrelationCandidate, IncidentComplaint, IncidentEvent, Incident)]
        assert totals == [3, 2, 2, 1]  # one row per pair (b-a, b-c, c-a); one incident with a and b
        assert await count(s, AuditLog, AuditLog.action_code == "incident.auto_grouped") == 1


async def test_third_complaint_joins_existing_incident_with_single_membership(auth_db):
    async with auth_db() as s:
        a = await make(s)
        b = await make(s, east_m=15, hours=1)
        first = await correlate_complaint(s, b.id, config=CFG)
        c = await make(s, east_m=8, hours=2)  # arrives after a and b were grouped
        second = await correlate_complaint(s, c.id, config=CFG)
        guard = (await candidate(s, c.id, b.id)).components["_meta"]["chaining_guard"]
        assert guard["passed"] and guard["eligible_members"] == guard["active_members"] == 2

        assert second.incident_id == first.incident_id and not second.created_incident
        for complaint in (a, b, c):
            assert await count(s, IncidentComplaint, IncidentComplaint.complaint_id == complaint.id,
                               IncidentComplaint.removed_at.is_(None)) == 1
        assert await count(s, Incident) == 1


async def test_chaining_guard_blocks_weak_transitive_join(auth_db):
    async with auth_db() as s:
        a = await make(s, east_m=-400)
        b = await make(s, east_m=-380)
        d = await make(s, east_m=0)
        incident = await seed_incident(s, [a, b, d])
        c = await make(s, east_m=20, hours=1)  # strong with d, far from a and b
        result = await correlate_complaint(s, c.id, config=CFG)

        cand = await candidate(s, c.id, d.id)
        assert cand.status == "not_eligible" and not cand.eligible and not cand.auto_eligible
        guard = cand.components["_meta"]["chaining_guard"]
        assert guard == {"incident_id": str(incident.id), "active_members": 3, "eligible_members": 1, "passed": False}
        assert result.auto_grouped == 0 and await active(s, c.id) is None


async def test_existing_incidents_are_never_merged_automatically(auth_db):
    async with auth_db() as s:
        a = await make(s)
        b = await make(s, east_m=10, hours=1)
        first = await seed_incident(s, [a])
        second = await seed_incident(s, [b])
        await correlate_complaint(s, b.id, config=CFG)

        cand = await candidate(s, b.id, a.id)
        assert cand.status == "proposed"  # left for staff; approval would be a merge
        assert (await active(s, a.id)).incident_id == first.id
        assert (await active(s, b.id)).incident_id == second.id
        assert (await s.get(Incident, second.id)).merged_into_id is None
        assert await count(s, IncidentEvent, IncidentEvent.event_type == "auto_grouped") == 0


async def test_missing_embedding_is_recorded_as_missing_and_not_auto_grouped(auth_db):
    async with auth_db() as s:
        a = await make(s, vector=None)
        b = await make(s, east_m=10, hours=1, vector=None)
        await correlate_complaint(s, b.id, config=CFG)

        cand = await candidate(s, b.id, a.id)
        assert "semantic" in cand.missing and cand.components["semantic"]["score"] is None
        assert cand.status == "proposed" and not cand.auto_eligible
        assert await count(s, Incident) == 0


async def test_stale_version_embedding_counts_as_missing_semantic(auth_db):
    # Requirements 1.2, 1.6: `a` was reprocessed to v2 but only has a v1 embedding.
    async with auth_db() as s:
        a = await make(s, vector=0)
        far = await make(s, east_m=5_000, vector=0)  # identical vector, only reachable by semantic search
        for stale in (a, far):
            stale.analysis_version = 2
        await s.commit()
        b = await make(s, east_m=10, hours=1, vector=0)
        await correlate_complaint(s, b.id, config=CFG)

        cand = await candidate(s, b.id, a.id)
        assert "semantic" in cand.missing and cand.components["semantic"]["score"] is None
        assert cand.status == "proposed" and not cand.auto_eligible
        assert await candidate(s, b.id, far.id) is None  # stale vector is not searched
        assert await count(s, Incident) == 0
        assert await count(s, ComplaintEmbedding, ComplaintEmbedding.complaint_id == a.id) == 1  # v1 kept


async def test_demo_shared_secondary_category_is_proposed_not_auto_grouped(auth_db):
    # Live-demo regression (synthetic): road damage Roads .95 / Drainage .60 and
    # waterlogging Drainage .90 / Roads .30 share Drainage, which is not the road
    # report's top AI category. The pair must go to human review.
    async with auth_db() as s:
        road = await make(s, domain="roads", vector=0, candidates=[
            {"domain": "roads", "confidence": 0.95}, {"domain": "drainage", "confidence": 0.60}])
        water = await make(s, east_m=15, hours=1, domain="drainage", vector=0, candidates=[
            {"domain": "drainage", "confidence": 0.90}, {"domain": "roads", "confidence": 0.30}])
        result = await correlate_complaint(s, water.id, config=CFG)

        cand = await candidate(s, water.id, road.id)
        assert cand.status == "proposed" and cand.eligible and not cand.auto_eligible
        meta = cand.components["_meta"]
        assert meta["best_domains"] == ["drainage", "drainage"] and not cand.cross_category
        assert "related_shared_category_not_top_ai_category" in meta["auto_blockers"]
        assert meta["category_related"]["ai_top_domain"] == "roads"
        assert result.auto_grouped == 0 and result.proposed == 1
        assert await active(s, road.id) is None and await active(s, water.id) is None
        assert await count(s, Incident) == 0


async def test_keyword_only_category_is_never_auto_grouped(auth_db):
    async with auth_db() as s:
        a = await make(s)
        b = await make(s, east_m=10, hours=1, candidates=[])  # categories from local keywords only
        await correlate_complaint(s, b.id, config=CFG)

        cand = await candidate(s, b.id, a.id)
        assert cand.status == "proposed" and not cand.auto_eligible
        assert "new_category_keyword_only" in cand.components["_meta"]["auto_blockers"]
        assert await count(s, Incident) == 0


async def test_auto_grouped_candidate_records_no_blockers(auth_db):
    async with auth_db() as s:
        a = await make(s)
        b = await make(s, east_m=10, hours=1)
        await correlate_complaint(s, b.id, config=CFG)
        cand = await candidate(s, b.id, a.id)
        assert cand.status == "auto_approved" and cand.components["_meta"]["auto_blockers"] == []


async def test_uncertain_category_is_never_auto_grouped(auth_db):
    async with auth_db() as s:
        a = await make(s)
        b = await make(s, east_m=10, hours=1, uncertain=True)
        await correlate_complaint(s, b.id, config=CFG)
        assert (await candidate(s, b.id, a.id)).status == "proposed"


@pytest.mark.parametrize("status", ["submitted", "processing"])
async def test_unanalysed_complaints_are_skipped(auth_db, status):
    async with auth_db() as s:
        a = await make(s)
        a.status = status
        await s.commit()
        b = await make(s, east_m=10, hours=1)
        assert (await correlate_complaint(s, a.id, config=CFG)).status == "not_ready"
        result = await correlate_complaint(s, b.id, config=CFG)
        assert result.considered == 0 and await count(s, CorrelationCandidate) == 0


class _PgError(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


class _RecordingSession:
    def __init__(self) -> None:
        self.rolled_back = False

    async def rollback(self) -> None:
        self.rolled_back = True


@pytest.mark.parametrize("sqlstate, retryable", [("40P01", True), ("40001", True), ("42P01", False)])
async def test_deadlock_and_serialization_failures_become_retryable_conflicts(monkeypatch, sqlstate, retryable):
    """Live PostgreSQL showed concurrent runs on related complaints can deadlock (40P01);
    the job must see a retryable conflict, while other database errors propagate."""
    import uuid

    from sqlalchemy.exc import DBAPIError

    from app.intelligence.correlation import engine as eng

    async def failing(*_args, **_kwargs):
        raise DBAPIError("SELECT 1", {}, _PgError(sqlstate))

    monkeypatch.setattr(eng, "_correlate", failing)
    session = _RecordingSession()
    expected = eng.CorrelationConflictError if retryable else DBAPIError
    with pytest.raises(expected):
        await eng.correlate_complaint(session, uuid.uuid4(), config=ScoringConfig())  # type: ignore[arg-type]
    assert session.rolled_back is retryable
