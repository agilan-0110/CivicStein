"""Staff incident and correlation API (Spec 05, Requirements 4.1-4.5 and 6.1-6.5).

Happy paths and core authorization on isolated SQLite. All complaints are
synthetic; candidates are inserted directly with the engine's JSON shape.
Deeper authorization, privacy and concurrency tests belong to task 4.2.
"""

from __future__ import annotations

import itertools
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.intelligence.correlation.scoring import ENGINE_VERSION, HEURISTIC_NOTE
from app.modules.audit.models import AuditLog
from app.modules.complaints.models import Complaint
from app.modules.incidents import repository as repo
from app.modules.incidents.models import CorrelationCandidate, IncidentComplaint, IncidentEvent
from tests.auth_helpers import ROADS_ID, WATER_ID, bearer, create_user, login

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
_seq = itertools.count(1)


async def _complaint(factory, domain: str, *, citizen_id=None, east: float = 0.0) -> Complaint:
    n = next(_seq)
    async with factory() as s:
        c = Complaint(reference=f"CS-2026-A{n:07d}", submission_type="citizen" if citizen_id else "guest",
                      citizen_id=citizen_id, description=f"Synthetic {domain} report {n}.", status="awaiting_review",
                      latitude=13.08271234, longitude=80.27071234 + east, gps_accuracy_m=8.0,
                      received_at=T0 + timedelta(hours=n), ai_status="complete",
                      preliminary_categories=[{"domain": domain, "confidence": 0.8}])
        s.add(c)
        await s.commit()
        return c


async def _candidate(factory, a: Complaint, b: Complaint, domains: tuple[str, str]) -> CorrelationCandidate:
    components = {
        name: {"score": 0.7, "weight": w, "missing": False, "explanation": f"{name} evidence", "evidence": {}}
        for name, w in (("spatial", 0.3), ("dependency", 0.3), ("semantic", 0.25), ("temporal", 0.1))
    }
    components["history"] = {"score": None, "weight": 0.05, "missing": True, "explanation": "none", "evidence": {}}
    components["_meta"] = {"best_domains": list(domains), "cross_category": domains[0] != domains[1],
                           "note": HEURISTIC_NOTE}
    async with factory() as s:
        c = CorrelationCandidate(complaint_id=b.id, related_complaint_id=a.id, engine_version=ENGINE_VERSION,
                                 rules_version="2026.12-r1", total_score=0.7, components=components,
                                 missing=["history"], eligible=True, auto_eligible=False,
                                 cross_category=domains[0] != domains[1], distance_m=23.4, status="proposed")
        s.add(c)
        await s.commit()
        return c


async def _headers(client, factory, email: str, role: str, department_id=None) -> dict:
    await create_user(factory, email=email, role=role, department_id=department_id)
    response = await login(client, email)
    assert response.status_code == 200, response.text
    return bearer(response)


async def _count(factory, model, *where) -> int:
    async with factory() as s:
        return await s.scalar(select(func.count()).select_from(model).where(*where))


async def test_citizen_and_anonymous_cannot_use_staff_endpoints(client, auth_db):
    citizen = await _headers(client, auth_db, "citizen@example.test", "citizen")
    for path in ("/api/v1/incidents", "/api/v1/correlations", "/api/v1/staff/overview"):
        assert (await client.get(path, headers=citizen)).status_code == 403
        assert (await client.get(path)).status_code == 401


async def test_official_approves_same_category_candidate_and_sees_incident(client, auth_db):
    citizen_id = await create_user(auth_db, email="owner@example.test", role="citizen")
    a = await _complaint(auth_db, "water_supply", citizen_id=citizen_id)
    b = await _complaint(auth_db, "water_supply", east=0.0002)
    cand = await _candidate(auth_db, a, b, ("water_supply", "water_supply"))
    official = await _headers(client, auth_db, "water.official@example.test", "official", WATER_ID)
    roads = await _headers(client, auth_db, "roads.official@example.test", "official", ROADS_ID)

    listed = (await client.get("/api/v1/correlations", headers=official)).json()
    assert listed["total"] == 1 and listed["items"][0]["note"] == HEURISTIC_NOTE
    item = listed["items"][0]
    assert item["components"]["history"]["missing"] is True and "_meta" not in item["components"]
    assert item["complaint"]["latitude"] == 13.0827 and "citizen_id" not in item["complaint"]
    assert (await client.get("/api/v1/correlations", headers=roads)).json()["total"] == 0
    assert (await client.get(f"/api/v1/correlations/{cand.id}", headers=roads)).status_code == 404

    assert (await client.post(f"/api/v1/correlations/{cand.id}/approve", json={"reason": "  "},
                              headers=official)).status_code == 422
    response = await client.post(f"/api/v1/correlations/{cand.id}/approve",
                                 json={"reason": "Same leaking main."}, headers=official)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created_incident"] and body["candidate"]["status"] == "approved"
    assert "root cause" in body["note"]
    ref = body["incident_reference"]
    again = await client.post(f"/api/v1/correlations/{cand.id}/approve", json={"reason": "x"}, headers=official)
    assert again.status_code == 409 and again.json()["error"]["code"] == "CONFLICT"

    detail = (await client.get(f"/api/v1/incidents/{ref}", headers=official)).json()
    assert detail["active_complaints"] == 2 and detail["domains"] == ["water_supply"]
    assert {m["reference"] for m in detail["complaints"]} == {a.reference, b.reference}
    assert all(m["distance_from_centroid_m"] is not None for m in detail["complaints"])
    assert (await client.get(f"/api/v1/incidents/{ref}", headers=roads)).status_code == 404
    assert len((await client.get(f"/api/v1/incidents/{ref}/complaints", headers=official)).json()) == 2
    assert len((await client.get(f"/api/v1/incidents/{ref}/candidates", headers=official)).json()) == 1
    listing = (await client.get("/api/v1/incidents", headers=official)).json()
    assert [i["reference"] for i in listing["items"]] == [ref]
    assert (await client.get("/api/v1/incidents", headers=roads)).json()["total"] == 0

    history = (await client.get(f"/api/v1/incidents/{ref}/history", headers=official)).json()["items"]
    assert {(h["kind"], h["type"]) for h in history} >= {
        ("event", "created"), ("event", "approved"), ("audit", "incident.candidate_approved")}
    assert all(h["reason"] == "Same leaking main." for h in history)

    overview = (await client.get("/api/v1/staff/overview", headers=official)).json()
    assert (overview["active_incidents"], overview["complaints_in_active_incidents"], overview["approved"],
            overview["pending_proposals"]) == (1, 2, 1, 0)
    assert (await client.get("/api/v1/staff/overview", headers=roads)).json()["active_incidents"] == 0

    owner = bearer(await login(client, "owner@example.test"))
    mine = (await client.get(f"/api/v1/complaints/{a.reference}", headers=owner)).json()
    assert mine["incident_reference"] == ref and b.reference not in str(mine)


async def test_cross_category_requires_supervisor_and_reject_records_reason(client, auth_db):
    a = await _complaint(auth_db, "water_supply")
    b = await _complaint(auth_db, "roads")
    c = await _complaint(auth_db, "roads", east=0.0001)
    cross = await _candidate(auth_db, a, b, ("water_supply", "roads"))
    same = await _candidate(auth_db, b, c, ("roads", "roads"))
    official = await _headers(client, auth_db, "w.off@example.test", "official", WATER_ID)
    supervisor = await _headers(client, auth_db, "r.sup@example.test", "supervisor", ROADS_ID)

    listed = (await client.get("/api/v1/correlations?cross_category=true", headers=official)).json()
    assert listed["total"] == 1 and listed["items"][0]["requires_supervisor"] is True
    denied = await client.post(f"/api/v1/correlations/{cross.id}/approve", json={"reason": "r"}, headers=official)
    assert denied.status_code == 403
    ok = await client.post(f"/api/v1/correlations/{cross.id}/approve",
                           json={"reason": "Leak undermining the road."}, headers=supervisor)
    assert ok.status_code == 200
    ref = ok.json()["incident_reference"]

    rejected = await client.post(f"/api/v1/correlations/{same.id}/reject",
                                 json={"reason": "Different potholes."}, headers=supervisor)
    assert rejected.status_code == 200 and rejected.json()["candidate"]["status"] == "rejected"
    assert rejected.json()["incident_reference"] == ref
    assert await _count(auth_db, IncidentEvent, IncidentEvent.event_type == "rejected",
                        IncidentEvent.reason == "Different potholes.") == 1
    assert await _count(auth_db, AuditLog, AuditLog.action_code == "incident.candidate_rejected") == 1
    assert (await client.post(f"/api/v1/correlations/{same.id}/reject", json={"reason": "again"},
                              headers=supervisor)).status_code == 409


async def test_supervisor_merges_and_splits_with_history(client, auth_db):
    members = [await _complaint(auth_db, "water_supply", east=i * 0.0001) for i in range(4)]
    async with auth_db() as s:
        first = await repo.create_incident(s, domains=["water_supply"])
        second = await repo.create_incident(s, domains=["water_supply"])
        for incident, group in ((first, members[:2]), (second, members[2:])):
            for m in group:
                await repo.add_membership(s, incident_id=incident.id, complaint_id=m.id, source="seed", reason="seed")
        await s.commit()
    official = await _headers(client, auth_db, "w.off2@example.test", "official", WATER_ID)
    supervisor = await _headers(client, auth_db, "w.sup@example.test", "supervisor", WATER_ID)
    roads_sup = await _headers(client, auth_db, "r.sup2@example.test", "supervisor", ROADS_ID)

    body = {"target_reference": first.reference, "reason": "Same burst main."}
    assert (await client.post(f"/api/v1/incidents/{second.reference}/merge", json=body,
                              headers=official)).status_code == 403
    assert (await client.post(f"/api/v1/incidents/{second.reference}/merge", json=body,
                              headers=roads_sup)).status_code == 404
    assert (await client.post(f"/api/v1/incidents/{first.reference}/merge", json=body,
                              headers=supervisor)).status_code == 409  # self-merge
    merged = await client.post(f"/api/v1/incidents/{second.reference}/merge", json=body, headers=supervisor)
    assert merged.status_code == 200, merged.text
    assert sorted(merged.json()["moved_complaints"]) == sorted(m.reference for m in members[2:])
    src = (await client.get(f"/api/v1/incidents/{second.reference}", headers=supervisor)).json()
    assert src["status"] == "merged" and src["merged_into_reference"] == first.reference
    assert src["active_complaints"] == 0
    assert (await client.get(f"/api/v1/incidents/{first.reference}", headers=supervisor)).json()[
        "active_complaints"] == 4
    assert (await client.get("/api/v1/incidents?status=merged", headers=supervisor)).json()["total"] == 1

    split = await client.post(f"/api/v1/incidents/{first.reference}/split", headers=supervisor, json={
        "complaint_references": [members[3].reference], "mode": "new_incident", "reason": "Separate valve."})
    assert split.status_code == 200, split.text
    new_ref = split.json()["new_incident_reference"]
    assert new_ref and split.json()["removed_complaints"] == [members[3].reference]
    standalone = await client.post(f"/api/v1/incidents/{first.reference}/split", headers=supervisor, json={
        "complaint_references": [members[2].reference], "mode": "standalone", "reason": "Unrelated."})
    assert standalone.status_code == 200 and standalone.json()["new_incident_reference"] is None
    emptying = await client.post(f"/api/v1/incidents/{first.reference}/split", headers=supervisor, json={
        "complaint_references": [m.reference for m in members[:2]], "mode": "standalone", "reason": "all"})
    assert emptying.status_code == 422

    # History is kept: removed memberships remain as rows.
    assert await _count(auth_db, IncidentComplaint, IncidentComplaint.complaint_id == members[3].id) == 3
    assert await _count(auth_db, IncidentComplaint, IncidentComplaint.complaint_id == members[2].id,
                        IncidentComplaint.removed_at.is_(None)) == 0
    history = (await client.get(f"/api/v1/incidents/{first.reference}/history", headers=supervisor)).json()["items"]
    types = [h["type"] for h in history if h["kind"] == "event"]
    assert types.count("merged") == 1 and types.count("split") == 2
    assert {"incident.merged", "incident.split"} <= {h["type"] for h in history if h["kind"] == "audit"}
    new_history = (await client.get(f"/api/v1/incidents/{new_ref}/history", headers=supervisor)).json()["items"]
    assert {"created", "split"} <= {h["type"] for h in new_history}


async def test_reprocess_endpoint_requires_scoped_supervisor(client, auth_db):
    complaint = await _complaint(auth_db, "water_supply")
    official = await _headers(client, auth_db, "w.off3@example.test", "official", WATER_ID)
    roads_sup = await _headers(client, auth_db, "r.sup3@example.test", "supervisor", ROADS_ID)
    supervisor = await _headers(client, auth_db, "w.sup3@example.test", "supervisor", WATER_ID)
    url = f"/api/v1/staff/complaints/{complaint.reference}/reprocess"

    assert (await client.post(url, json={"reason": "retry"}, headers=official)).status_code == 403
    assert (await client.post(url, json={"reason": "retry"}, headers=roads_sup)).status_code == 404
    assert (await client.post(url, json={"reason": ""}, headers=supervisor)).status_code == 422
    response = await client.post(url, json={"reason": "Classifier outage resolved."}, headers=supervisor)
    assert response.status_code == 202, response.text
    assert response.json() == {"reference": complaint.reference, "previous_version": 1, "analysis_version": 2,
                               "status": "processing", "job_status": "queued"}
    assert (await client.post(url, json={"reason": "again"}, headers=supervisor)).status_code == 409
