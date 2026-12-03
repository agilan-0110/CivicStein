"""Merged incident lifecycle (Spec 05, Requirements 4.6 and 4.7, task 7.2).

Isolated SQLite with synthetic data only. Service functions are called directly
with an administrator scope; authorization is covered in test_incidents_security.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta

import pytest
from hypothesis import given, strategies as st
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import AppValidationError, ConflictError
from app.intelligence.correlation.engine import _nearby_incidents, correlate_complaint
from app.modules.complaints.models import Complaint
from app.modules.incidents import repository as repo
from app.modules.incidents import service
from app.modules.incidents.models import Incident, IncidentComplaint, IncidentEvent
from app.modules.users.models import User
from tests.auth_helpers import create_user
from tests.test_correlation_engine import CFG, make, seed_incident
from tests.test_correlation_properties import DB, _fresh_db, _make, complaint_spec

pytestmark = pytest.mark.usefixtures("patched_env")
REASON = "Synthetic lifecycle test reason."


async def admin_scope(factory) -> service.StaffScope:
    user_id = await create_user(factory, email=f"admin-{uuid.uuid4().hex[:8]}@example.test", role="admin",
                                password=None)
    async with factory() as s:
        return service.StaffScope(user=await s.get(User, user_id), department_code=None)


async def active_count(session, incident_id) -> int:
    return await session.scalar(select(func.count()).select_from(IncidentComplaint).where(
        IncidentComplaint.incident_id == incident_id, IncidentComplaint.removed_at.is_(None)))


async def merged_pair(factory):
    """Two open water incidents (a, b) and (c); a-b merged into c."""
    async with factory() as s:
        a, b = await make(s), await make(s, east_m=10)
        c = await make(s, east_m=20)
        source = await seed_incident(s, [a, b])
        target = await seed_incident(s, [c])
    scope = await admin_scope(factory)
    async with factory() as s:
        await service.merge_incidents(s, scope, source.reference, target.reference, REASON)
    return scope, source, target, (a, b, c)


async def test_merge_sets_status_merged_and_moves_every_active_member(auth_db):
    scope, source, target, (a, b, c) = await merged_pair(auth_db)
    async with auth_db() as s:
        src, tgt = await s.get(Incident, source.id), await s.get(Incident, target.id)
        assert (src.status, src.merged_into_id) == ("merged", target.id)
        assert tgt.status == "open" and tgt.merged_into_id is None
        assert await active_count(s, source.id) == 0 and await active_count(s, target.id) == 3
        history = await s.scalar(select(func.count()).select_from(IncidentComplaint).where(
            IncidentComplaint.incident_id == source.id, IncidentComplaint.removed_at.is_not(None)))
        assert history == 2  # membership history is retained
        events = set(await s.scalars(select(IncidentEvent.event_type).where(IncidentEvent.incident_id == source.id)))
        assert "merged" in events
        # The citizen view resolves to the surviving incident.
        assert await service.incident_reference_for_complaint(s, a.id) == target.reference
        detail = await service.incident_detail(s, scope, source.reference)
        assert detail.status == "merged" and detail.merged_into_reference == target.reference


async def test_merged_incidents_are_excluded_from_open_lists_and_overview(auth_db):
    scope, source, target, _ = await merged_pair(auth_db)
    async with auth_db() as s:
        open_rows, open_total = await service.list_incidents(s, scope, status="open", domain=None, page=1, page_size=50)
        assert open_total == 1 and [r.reference for r in open_rows] == [target.reference]
        merged_rows, _ = await service.list_incidents(s, scope, status="merged", domain=None, page=1, page_size=50)
        assert [r.reference for r in merged_rows] == [source.reference]
        ov = await service.overview(s, scope)
        assert ov.active_incidents == 1 and ov.complaints_in_active_incidents == 3


@pytest.mark.parametrize("action", ["merge_source", "merge_target", "split"])
async def test_merge_or_split_involving_a_merged_incident_is_a_conflict(auth_db, action):
    scope, source, target, (a, _, c) = await merged_pair(auth_db)
    async with auth_db() as s:
        other = await seed_incident(s, [await make(s, east_m=30)])
    async with auth_db() as s:
        with pytest.raises(ConflictError):
            if action == "merge_source":
                await service.merge_incidents(s, scope, source.reference, other.reference, REASON)
            elif action == "merge_target":
                await service.merge_incidents(s, scope, other.reference, source.reference, REASON)
            else:
                await service.split_incident(s, scope, source.reference, [a.reference], "standalone", REASON)
    async with auth_db() as s:
        assert (await s.get(Incident, other.id)).status == "open"
        assert await active_count(s, other.id) == 1 and await active_count(s, source.id) == 0


@pytest.mark.parametrize("status,merged_into", [("merged", False), ("open", True)])
async def test_database_rejects_inconsistent_status_and_merged_into(auth_db, status, merged_into):
    async with auth_db() as s:
        target = await repo.create_incident(s, domains=["roads"])
        await s.commit()
        s.add(Incident(reference="INC-2026-BADSTATE", status=status, domains=["roads"],
                       merged_into_id=target.id if merged_into else None))
        with pytest.raises(IntegrityError):
            await s.flush()


async def test_history_signal_ignores_merged_incidents(auth_db):
    _, source, target, (a, _, _) = await merged_pair(auth_db)
    async with auth_db() as s:
        complaint = await s.get(Complaint, a.id)
        # Same centroid and creation time for both, so only the status differs.
        for iid in (source.id, target.id):
            inc = await s.get(Incident, iid)
            inc.centroid_latitude, inc.centroid_longitude = complaint.latitude, complaint.longitude
            inc.created_at = complaint.received_at - timedelta(days=30)
        await s.commit()
        nearby = {i.id for i in await _nearby_incidents(s, complaint, CFG)}
        assert target.id in nearby and source.id not in nearby


async def test_engine_never_joins_an_incident_marked_merged(auth_db):
    """Defensive: even with a stale active membership, a merged incident is never a join target."""
    async with auth_db() as s:
        a = await make(s)
        stale = await seed_incident(s, [a])
        survivor = await repo.create_incident(s, domains=["water_supply"])
        stale.status, stale.merged_into_id = "merged", survivor.id
        await s.commit()
        b = await make(s, east_m=15, hours=1)
        result = await correlate_complaint(s, b.id, config=CFG)
        assert result.auto_grouped == 0
        assert await repo.active_membership(s, b.id) is None
        assert await active_count(s, stale.id) == 1  # unchanged; nothing joined


async def test_approval_into_a_merged_incident_is_a_conflict(auth_db):
    from tests.test_incidents_security import candidate as proposed_candidate

    scope = await admin_scope(auth_db)
    async with auth_db() as s:
        a = await make(s)
        stale = await seed_incident(s, [a])
        survivor = await repo.create_incident(s, domains=["water_supply"])
        stale.status, stale.merged_into_id = "merged", survivor.id
        await s.commit()
        b = await make(s, east_m=15, hours=1)
    cand = await proposed_candidate(auth_db, b, a, ("water_supply", "water_supply"))
    async with auth_db() as s:
        with pytest.raises(ConflictError):
            await service.approve_candidate(s, scope, cand.id, REASON)
    async with auth_db() as s:
        assert await repo.active_membership(s, b.id) is None


# ------------------------------------------------------------------ #
# Property 6: Merged incidents hold no active members
# ------------------------------------------------------------------ #

lifecycle_op = st.one_of(
    st.tuples(st.just("add"), complaint_spec),
    st.tuples(st.just("run"), st.integers(min_value=0, max_value=20)),
    st.tuples(st.just("seed"), st.integers(min_value=0, max_value=20)),
    st.tuples(st.just("merge"), st.tuples(st.integers(0, 20), st.integers(0, 20))),
    st.tuples(st.just("split"), st.tuples(st.integers(0, 20), st.integers(0, 20), st.booleans())),
)


async def _check_invariant(session) -> None:
    merged = list(await session.scalars(select(Incident).where(Incident.status == "merged")))
    for inc in merged:
        assert inc.merged_into_id is not None
        assert await active_count(session, inc.id) == 0, inc.reference
    open_with_target = await session.scalar(select(func.count()).select_from(Incident).where(
        Incident.status == "open", Incident.merged_into_id.is_not(None)))
    assert open_with_target == 0


# Feature: complaint-correlation, Property 6: Merged incidents hold no active members
# **Validates: Requirements 4.6, 4.7**
@DB
@given(st.lists(complaint_spec, min_size=2, max_size=3), st.lists(lifecycle_op, min_size=1, max_size=12))
def test_property_merged_incidents_hold_no_active_members(initial, ops):
    async def scenario():
        engine, factory = await _fresh_db()
        try:
            scope = await admin_scope(factory)
            async with factory() as s:
                ids = [await _make(s, spec) for spec in initial]
            for kind, arg in ops:
                async with factory() as s:
                    incidents = list(await s.scalars(select(Incident).order_by(Incident.reference)))
                    if kind == "add":
                        ids.append(await _make(s, arg))
                    elif kind == "run":
                        await correlate_complaint(s, ids[arg % len(ids)], config=CFG)
                    elif kind == "seed":
                        cid = ids[arg % len(ids)]
                        if await repo.active_membership(s, cid) is None:
                            inc = await repo.create_incident(s, domains=["water_supply"])
                            await repo.add_membership(s, incident_id=inc.id, complaint_id=cid, source="seed",
                                                      reason="property seed")
                            await s.commit()
                    elif kind == "merge" and len(incidents) >= 2:
                        src, tgt = incidents[arg[0] % len(incidents)], incidents[arg[1] % len(incidents)]
                        try:
                            await service.merge_incidents(s, scope, src.reference, tgt.reference, REASON)
                            assert src.id != tgt.id and src.status == "merged"
                        except ConflictError:
                            pass  # self-merge or an already merged side
                    elif kind == "split" and incidents:
                        inc = incidents[arg[0] % len(incidents)]
                        refs = list(await s.scalars(
                            select(Complaint.reference).join(IncidentComplaint,
                                                             IncidentComplaint.complaint_id == Complaint.id)
                            .where(IncidentComplaint.incident_id == inc.id, IncidentComplaint.removed_at.is_(None))
                            .order_by(Complaint.reference)))
                        ref = refs[arg[1] % len(refs)] if refs else "CS-2026-NONE"
                        mode = "new_incident" if arg[2] else "standalone"
                        was_open = inc.status == "open"
                        try:
                            await service.split_incident(s, scope, inc.reference, [ref], mode, REASON)
                            assert was_open
                        except ConflictError:
                            assert not was_open
                        except AppValidationError:
                            pass  # not a member, or the last member
                async with factory() as s:
                    await _check_invariant(s)
        finally:
            await engine.dispose()

    asyncio.run(scenario())
