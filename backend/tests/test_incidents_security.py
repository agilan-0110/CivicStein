"""Incident and correlation security tests (Spec 05, task 4.2).

Covers Requirements 3.6, 5.2, 5.3, 6.2, 6.3 and 6.4: the authorization matrix,
department scoping (IDOR), role escalation, privacy of staff responses,
mandatory reasons, idempotent and concurrent decisions, idempotent correlation
and reprocessing rules.

Everything runs on isolated SQLite with synthetic data. Concurrency tests use a
file database with one connection per session and `BEGIN IMMEDIATE`, which
serializes writers the way the PostgreSQL row locks (`FOR UPDATE`) do.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError

from app.intelligence.correlation.engine import correlate_complaint
from app.intelligence.correlation.scoring import ENGINE_VERSION, HEURISTIC_NOTE, ScoringConfig
from app.intelligence.models import AIAnalysis, ComplaintEmbedding
from app.intelligence.reprocess import REPROCESS_ACTION
from app.modules.audit.models import AuditLog
from app.modules.complaints.models import Complaint, Evidence
from app.modules.incidents import repository as repo
from app.modules.incidents.models import CorrelationCandidate, Incident, IncidentComplaint, IncidentEvent
from app.workers.models import ProcessingJob
from app.workers.queue import CORRELATION_KIND, PIPELINE_KIND, new_job
from tests.auth_helpers import ROADS_ID, WATER_ID, bearer, create_user, login
from tests.report_helpers import store, submit  # noqa: F401  (store is a fixture)

STREETLIGHTS_ID = uuid.UUID("6a1f0c3e-0004-4c5e-9a00-000000000004")
T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
BASE_LAT, BASE_LON = 13.08271234, 80.27071234
DIMS = 384
CFG = ScoringConfig()
REASON = {"reason": "Synthetic review reason."}
_seq = itertools.count(1)


# ------------------------------------------------------------------ #
# Helpers
# ------------------------------------------------------------------ #


def _lon(east_m: float) -> float:
    return BASE_LON + east_m / (111_320.0 * math.cos(math.radians(BASE_LAT)))


def _vec(k: int) -> list[float]:
    v = [0.0] * DIMS
    v[k] = 1.0
    return v


async def seed(factory, domain: str = "water_supply", *, citizen_id=None, east_m: float = 0.0, hours: float = 0.0,
               landmark: str | None = None, binding: str | None = None, vector: int | None = None) -> Complaint:
    n = next(_seq)
    async with factory() as s:
        c = Complaint(reference=f"CS-2026-S{n:07d}", submission_type="citizen" if citizen_id else "guest",
                      citizen_id=citizen_id, tracking_binding=binding, description=f"Synthetic {domain} report {n}.",
                      status="awaiting_review", latitude=BASE_LAT, longitude=_lon(east_m), gps_accuracy_m=5.0,
                      landmark=landmark, received_at=T0 + timedelta(hours=hours), ai_status="complete",
                      preliminary_categories=[{"domain": domain, "confidence": 0.9}])
        s.add(c)
        await s.flush()
        s.add(AIAnalysis(complaint_id=c.id, kind="classification", version=1, status="ok",
                         result={"candidates": [{"domain": domain, "confidence": 0.9}], "uncertain": False}))
        if vector is not None:
            s.add(ComplaintEmbedding(complaint_id=c.id, analysis_version=1, model="test-fixed-vectors", dims=DIMS,
                                     embedding=_vec(vector), text_sha256="0" * 64, source="description"))
        await s.commit()
        return c


async def candidate(factory, new: Complaint, related: Complaint, domains: tuple[str, str]) -> CorrelationCandidate:
    """Insert a proposed candidate with the engine's JSON shape."""
    components = {
        name: {"score": 0.7, "weight": w, "missing": False, "explanation": f"{name} evidence", "evidence": {}}
        for name, w in (("spatial", 0.3), ("dependency", 0.3), ("semantic", 0.25), ("temporal", 0.1))
    }
    components["history"] = {"score": None, "weight": 0.05, "missing": True, "explanation": "none", "evidence": {}}
    cross = domains[0] != domains[1]
    components["_meta"] = {"best_domains": list(domains), "cross_category": cross, "note": HEURISTIC_NOTE}
    async with factory() as s:
        c = CorrelationCandidate(complaint_id=new.id, related_complaint_id=related.id, engine_version=ENGINE_VERSION,
                                 rules_version="2026.12-r1", total_score=0.7, components=components,
                                 missing=["history"], eligible=True, auto_eligible=False, cross_category=cross,
                                 distance_m=23.4, status="proposed")
        s.add(c)
        await s.commit()
        return c


async def incident(factory, members: list[Complaint], domains: list[str]) -> Incident:
    async with factory() as s:
        inc = await repo.create_incident(s, domains=domains)
        for m in members:
            await repo.add_membership(s, incident_id=inc.id, complaint_id=m.id, source="seed", reason="test seed")
        await s.commit()
        return inc


async def staff(client, factory, email: str, role: str, department_id=None) -> tuple[uuid.UUID, dict]:
    user_id = await create_user(factory, email=email, role=role, department_id=department_id)
    response = await login(client, email)
    assert response.status_code == 200, response.text
    return user_id, bearer(response)


async def count(factory, model, *where) -> int:
    async with factory() as s:
        return await s.scalar(select(func.count()).select_from(model).where(*where))


async def status_of(factory, candidate_id) -> str:
    async with factory() as s:
        return await s.scalar(select(CorrelationCandidate.status).where(CorrelationCandidate.id == candidate_id))


async def call(client, method: str, path: str, body=None, headers=None):
    if method == "GET":
        return await client.get(path, headers=headers or {})
    return await client.post(path, json=body, headers=headers or {})


@dataclass
class World:
    """Water-department data: two incidents, one proposed same-category pair."""

    inc: Incident
    other: Incident
    members: list[Complaint]
    cand: CorrelationCandidate
    loose: Complaint


async def water_world(factory) -> World:
    a = await seed(factory, "water_supply")
    b = await seed(factory, "water_supply", east_m=20)
    c = await seed(factory, "water_supply", east_m=40)
    d = await seed(factory, "water_supply", east_m=-300)
    e = await seed(factory, "water_supply", east_m=-310, hours=1)
    inc = await incident(factory, [a, b], ["water_supply"])
    other = await incident(factory, [c], ["water_supply"])
    cand = await candidate(factory, e, d, ("water_supply", "water_supply"))
    return World(inc=inc, other=other, members=[a, b], cand=cand, loose=d)


def staff_calls(w: World) -> list[tuple[str, str, dict | None]]:
    """Every staff endpoint, with valid bodies."""
    ref, cid = w.inc.reference, w.cand.id
    return [
        ("GET", "/api/v1/staff/overview", None),
        ("POST", f"/api/v1/staff/complaints/{w.loose.reference}/reprocess", REASON),
        ("GET", "/api/v1/incidents", None),
        ("GET", f"/api/v1/incidents/{ref}", None),
        ("GET", f"/api/v1/incidents/{ref}/complaints", None),
        ("GET", f"/api/v1/incidents/{ref}/candidates", None),
        ("GET", f"/api/v1/incidents/{ref}/history", None),
        ("POST", f"/api/v1/incidents/{ref}/merge", {"target_reference": w.other.reference, **REASON}),
        ("POST", f"/api/v1/incidents/{ref}/split",
         {"complaint_references": [w.members[0].reference], "mode": "standalone", **REASON}),
        ("GET", "/api/v1/correlations", None),
        ("GET", f"/api/v1/correlations/{cid}", None),
        ("POST", f"/api/v1/correlations/{cid}/approve", REASON),
        ("POST", f"/api/v1/correlations/{cid}/reject", REASON),
    ]


async def assert_unchanged(factory, w: World) -> None:
    assert await status_of(factory, w.cand.id) == "proposed"
    async with factory() as s:
        assert (await s.get(Incident, w.other.id)).merged_into_id is None
        assert (await s.get(Complaint, w.loose.id)).analysis_version == 1
    assert await count(factory, IncidentComplaint, IncidentComplaint.removed_at.is_not(None)) == 0
    assert await count(factory, AuditLog, AuditLog.action_code.like("incident.%")) == 0
    assert await count(factory, AuditLog, AuditLog.action_code == REPROCESS_ACTION) == 0


# ------------------------------------------------------------------ #
# Authorization matrix (Requirements 6.2, 6.3)
# ------------------------------------------------------------------ #


async def test_anonymous_guest_and_citizen_are_rejected_on_every_staff_endpoint(client, auth_db, store):
    w = await water_world(auth_db)
    await create_user(auth_db, email="cit.matrix@example.test", role="citizen")
    citizen = bearer(await login(client, "cit.matrix@example.test"))
    credential = (await submit(client)).json()["tracking_credential"]
    escalation = {"role": "admin", "department_id": str(WATER_ID), "decided_by_user_id": str(uuid.uuid4())}

    for method, path, body in staff_calls(w):
        assert (await call(client, method, path, body)).status_code == 401, path
        for header in (f"Guest {credential}", f"Bearer {credential}", "Bearer not-a-jwt", "Basic Zm9vOmJhcg=="):
            response = await call(client, method, path, body, {"Authorization": header})
            assert response.status_code == 401, (path, header)
        response = await call(client, method, path, {**(body or {}), **escalation} if body else None, citizen)
        assert response.status_code == 403, path
        assert response.json()["error"]["code"] == "FORBIDDEN"
    await assert_unchanged(auth_db, w)


async def test_other_department_staff_get_404_and_cannot_act(client, auth_db):
    w = await water_world(auth_db)
    _, roads_official = await staff(client, auth_db, "roads.idor@example.test", "official", ROADS_ID)
    _, roads_supervisor = await staff(client, auth_db, "roads.sup.idor@example.test", "supervisor", ROADS_ID)

    for headers in (roads_official, roads_supervisor):
        for method, path, body in staff_calls(w):
            response = await call(client, method, path, body, headers)
            if path in ("/api/v1/staff/overview", "/api/v1/incidents", "/api/v1/correlations"):
                assert response.status_code == 200, path
                body_json = response.json()
                assert body_json.get("total", 0) == 0 and body_json.get("active_incidents", 0) == 0
                assert w.inc.reference not in response.text and str(w.cand.id) not in response.text
            else:
                assert response.status_code == 404, (path, response.text)
                assert w.members[0].reference not in response.text
    # Merging a visible incident into an invisible one is also hidden.
    roads_inc = await incident(auth_db, [await seed(auth_db, "roads")], ["roads"])
    for headers in (roads_official, roads_supervisor):
        merge = await client.post(f"/api/v1/incidents/{roads_inc.reference}/merge", headers=headers,
                                  json={"target_reference": w.inc.reference, **REASON})
        assert merge.status_code == 404, merge.text
    # Unknown identifiers look the same as hidden ones.
    assert (await client.get(f"/api/v1/correlations/{uuid.uuid4()}", headers=roads_official)).status_code == 404
    assert (await client.get("/api/v1/incidents/INC-2026-ZZZZZZZZ", headers=roads_official)).status_code == 404
    await assert_unchanged(auth_db, w)


async def test_decision_rights_by_role_and_department(client, auth_db):
    a = await seed(auth_db, "water_supply")
    b = await seed(auth_db, "water_supply", east_m=10)
    c = await seed(auth_db, "roads", east_m=15)
    f = await seed(auth_db, "water_supply", east_m=500)
    g = await seed(auth_db, "roads", east_m=510)
    same = await candidate(auth_db, b, a, ("water_supply", "water_supply"))
    cross = await candidate(auth_db, c, b, ("roads", "water_supply"))
    cross2 = await candidate(auth_db, g, f, ("roads", "water_supply"))
    official_id, official = await staff(client, auth_db, "w.off.rights@example.test", "official", WATER_ID)
    other_id, _ = await staff(client, auth_db, "w.off2.rights@example.test", "official", WATER_ID)
    _, lights_sup = await staff(client, auth_db, "l.sup.rights@example.test", "supervisor", STREETLIGHTS_ID)
    roads_sup_id, roads_sup = await staff(client, auth_db, "r.sup.rights@example.test", "supervisor", ROADS_ID)
    admin_id, admin = await staff(client, auth_db, "admin.rights@example.test", "admin")

    # Body fields cannot escalate: role and decider always come from the session.
    escalate = {"reason": "Same leak.", "role": "admin", "decided_by_user_id": str(other_id),
                "status": "approved", "cross_category": False}
    denied = await client.post(f"/api/v1/correlations/{cross.id}/approve", json=escalate, headers=official)
    assert denied.status_code == 403 and await status_of(auth_db, cross.id) == "proposed"
    assert (await client.post(f"/api/v1/correlations/{cross.id}/reject", json=REASON,
                              headers=official)).status_code == 403
    ok = await client.post(f"/api/v1/correlations/{same.id}/approve", json=escalate, headers=official)
    assert ok.status_code == 200, ok.text
    async with auth_db() as s:
        decided = await s.get(CorrelationCandidate, same.id)
        assert decided.decided_by_user_id == official_id and decided.status == "approved"

    # A supervisor of an uninvolved department cannot see the candidate.
    assert (await client.post(f"/api/v1/correlations/{cross.id}/approve", json=REASON,
                              headers=lights_sup)).status_code == 404
    assert (await client.get(f"/api/v1/correlations/{cross.id}", headers=lights_sup)).status_code == 404
    # A supervisor of an involved department can decide cross-category.
    sup_ok = await client.post(f"/api/v1/correlations/{cross.id}/approve", json=REASON, headers=roads_sup)
    assert sup_ok.status_code == 200, sup_ok.text
    async with auth_db() as s:
        assert (await s.get(CorrelationCandidate, cross.id)).decided_by_user_id == roads_sup_id
    # Administrators decide anything.
    admin_ok = await client.post(f"/api/v1/correlations/{cross2.id}/reject", json=REASON, headers=admin)
    assert admin_ok.status_code == 200
    async with auth_db() as s:
        assert (await s.get(CorrelationCandidate, cross2.id)).decided_by_user_id == admin_id

    # Merge, split and reprocess: officials 403, involved supervisor and admin allowed.
    m1, m2, m3, m4 = [await seed(auth_db, "water_supply", east_m=900 + i) for i in range(4)]
    inc1 = await incident(auth_db, [m1, m2], ["water_supply"])
    inc2 = await incident(auth_db, [m3, m4], ["water_supply", "roads"])
    merge_body = {"target_reference": inc1.reference, **REASON, "role": "admin"}
    split_body = {"complaint_references": [m1.reference], "mode": "new_incident", **REASON}
    reprocess_url = f"/api/v1/staff/complaints/{f.reference}/reprocess"
    assert (await client.post(f"/api/v1/incidents/{inc2.reference}/merge", json=merge_body,
                              headers=official)).status_code == 403
    assert (await client.post(f"/api/v1/incidents/{inc1.reference}/split", json=split_body,
                              headers=official)).status_code == 403
    assert (await client.post(reprocess_url, json=REASON, headers=official)).status_code == 403
    assert (await client.post(reprocess_url, json=REASON, headers=lights_sup)).status_code == 404
    assert (await client.post(f"/api/v1/incidents/{inc2.reference}/merge", json=merge_body,
                              headers=lights_sup)).status_code == 404
    # The roads supervisor sees inc2 but not the water-only target: merge is hidden.
    assert (await client.post(f"/api/v1/incidents/{inc2.reference}/merge", json=merge_body,
                              headers=roads_sup)).status_code == 404
    _, water_sup = await staff(client, auth_db, "w.sup.rights@example.test", "supervisor", WATER_ID)
    assert (await client.post(f"/api/v1/incidents/{inc2.reference}/merge", json=merge_body,
                              headers=water_sup)).status_code == 200
    assert (await client.post(f"/api/v1/incidents/{inc1.reference}/split", json=split_body,
                              headers=water_sup)).status_code == 200
    assert (await client.post(reprocess_url, json=REASON, headers=water_sup)).status_code == 202
    g_url = f"/api/v1/staff/complaints/{g.reference}/reprocess"
    assert (await client.post(g_url, json=REASON, headers=roads_sup)).status_code == 202
    split_admin = {"complaint_references": [m2.reference], "mode": "standalone", **REASON}
    assert (await client.post(f"/api/v1/incidents/{inc1.reference}/split", json=split_admin,
                              headers=admin)).status_code == 200


async def test_deactivated_staff_lose_access_immediately(client, auth_db):
    w = await water_world(auth_db)
    user_id, headers = await staff(client, auth_db, "w.off.gone@example.test", "official", WATER_ID)
    assert (await client.get(f"/api/v1/incidents/{w.inc.reference}", headers=headers)).status_code == 200
    from app.modules.users.models import User

    async with auth_db() as s:
        (await s.get(User, user_id)).is_active = False
        await s.commit()
    assert (await client.get(f"/api/v1/incidents/{w.inc.reference}", headers=headers)).status_code == 401
    assert (await client.post(f"/api/v1/correlations/{w.cand.id}/approve", json=REASON,
                              headers=headers)).status_code == 401


# ------------------------------------------------------------------ #
# Privacy (Requirements 6.4, 6.5)
# ------------------------------------------------------------------ #

LANDMARK = "Behind synthetic-private-landmark house"
LANDMARK_GUEST = "Opposite synthetic-private-guest-landmark"
BINDING = "f1" * 32
STORAGE_PATH = "complaints/synthetic-private-storage-path/evidence.jpg"
TRANSCRIPT = "synthetic-private-transcript kuzhaai"
TRANSCRIPT_EN = "synthetic-private-english-transcript pipe"
COORD_KEYS = {"latitude", "longitude", "centroid_latitude", "centroid_longitude"}
FORBIDDEN_KEYS = {
    "citizen_id", "email", "display_name", "name", "phone", "tracking_binding", "tracking_credential",
    "tracking_token", "storage_path", "url", "signed_url", "evidence_id", "evidence_ids", "landmark",
    "transcript", "audio", "device_latitude", "device_longitude", "password_hash", "submission_type",
}


def _walk(value, path=""):
    if isinstance(value, dict):
        for k, v in value.items():
            yield path, k, v
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _walk(v, f"{path}[{i}]")


def assert_sanitized(payload, forbidden_text: list[str]) -> None:
    text = json.dumps(payload)
    for secret in forbidden_text:
        assert secret not in text, secret
    for path, key, value in _walk(payload):
        assert key not in FORBIDDEN_KEYS, f"{path}.{key}"
        if key in COORD_KEYS and value is not None:
            assert round(value, 4) == value, f"{path}.{key}={value}"


async def test_staff_responses_never_expose_private_fields(client, auth_db):
    citizen_id = await create_user(auth_db, email="priya.private@example.test", role="citizen")
    a = await seed(auth_db, "water_supply", citizen_id=citizen_id, landmark=LANDMARK, vector=0)
    b = await seed(auth_db, "water_supply", east_m=20, hours=1, landmark=LANDMARK_GUEST, binding=BINDING, vector=0)
    c = await seed(auth_db, "roads", east_m=15, hours=2, vector=0)
    async with auth_db() as s:
        evidence = Evidence(complaint_id=a.id, kind="photo", storage_path=STORAGE_PATH, content_type="image/jpeg",
                            size_bytes=10, sha256="a" * 64, perceptual_hash="0" * 16)
        s.add(evidence)
        s.add(AIAnalysis(complaint_id=a.id, kind="transcription", version=1, status="ok",
                         result={"original_text": TRANSCRIPT, "english_text": TRANSCRIPT_EN, "language": "ta"}))
        await s.commit()
        evidence_id = evidence.id
        grouped = await correlate_complaint(s, b.id, config=CFG)
        await correlate_complaint(s, c.id, config=CFG)
    assert grouped.auto_grouped == 1
    ref = grouped.incident_reference or (await _ref_of(auth_db, grouped.incident_id))
    _, admin = await staff(client, auth_db, "admin.privacy@example.test", "admin")
    _, official = await staff(client, auth_db, "w.off.privacy@example.test", "official", WATER_ID)

    payloads = []
    for headers in (admin, official):
        for path in ("/api/v1/staff/overview", "/api/v1/incidents", f"/api/v1/incidents/{ref}",
                     f"/api/v1/incidents/{ref}/complaints", f"/api/v1/incidents/{ref}/candidates",
                     f"/api/v1/incidents/{ref}/history", "/api/v1/correlations",
                     "/api/v1/correlations?status=auto_approved", "/api/v1/correlations?status=not_eligible"):
            response = await client.get(path, headers=headers)
            assert response.status_code == 200, (path, response.text)
            payloads.append(response.json())
    async with auth_db() as s:
        proposed = list(await s.scalars(select(CorrelationCandidate).where(CorrelationCandidate.status == "proposed")
                                        .order_by(CorrelationCandidate.id)))
        all_ids = list(await s.scalars(select(CorrelationCandidate.id)))
    assert len(proposed) >= 2 and all(p.cross_category for p in proposed)
    for cid in all_ids:
        payloads.append((await client.get(f"/api/v1/correlations/{cid}", headers=admin)).json())
    approved = await client.post(f"/api/v1/correlations/{proposed[0].id}/approve", json=REASON, headers=admin)
    rejected = await client.post(f"/api/v1/correlations/{proposed[1].id}/reject", json=REASON, headers=admin)
    assert approved.status_code == 200 and rejected.status_code == 200
    split = await client.post(f"/api/v1/incidents/{ref}/split", headers=admin, json={
        "complaint_references": [c.reference], "mode": "new_incident", **REASON})
    assert split.status_code == 200, split.text
    new_ref = split.json()["new_incident_reference"]
    other = await seed(auth_db, "water_supply", east_m=30, hours=3)
    target = await incident(auth_db, [other], ["water_supply"])
    merged = await client.post(f"/api/v1/incidents/{new_ref}/merge", headers=admin,
                               json={"target_reference": target.reference, **REASON})
    assert merged.status_code == 200, merged.text
    payloads += [approved.json(), rejected.json(), split.json(), merged.json()]
    for path in (f"/api/v1/incidents/{ref}", f"/api/v1/incidents/{ref}/history",
                 f"/api/v1/incidents/{target.reference}/history", f"/api/v1/incidents/{new_ref}"):
        payloads.append((await client.get(path, headers=admin)).json())

    forbidden = [str(citizen_id), "priya.private", LANDMARK, LANDMARK_GUEST, BINDING, STORAGE_PATH,
                 str(evidence_id), TRANSCRIPT, TRANSCRIPT_EN, "synthetic-private", repr(BASE_LAT), repr(BASE_LON)]
    for payload in payloads:
        assert_sanitized(payload, forbidden)
    # The sanitized brief still carries what staff need for triage.
    detail = payloads[2]
    assert {m["reference"] for m in detail["complaints"]} == {a.reference, b.reference}
    assert detail["complaints"][0]["latitude"] == round(BASE_LAT, 4)


async def _ref_of(factory, incident_id) -> str:
    async with factory() as s:
        return await s.scalar(select(Incident.reference).where(Incident.id == incident_id))


async def test_citizens_and_guests_see_only_their_own_incident_reference(client, auth_db, store):
    await create_user(auth_db, email="owner.vis@example.test", role="citizen")
    await create_user(auth_db, email="stranger.vis@example.test", role="citizen")
    owner = bearer(await login(client, "owner.vis@example.test"))
    stranger = bearer(await login(client, "stranger.vis@example.test"))
    mine = (await submit(client, headers=owner)).json()["reference"]
    guest_body = (await submit(client)).json()
    guest_ref, credential = guest_body["reference"], guest_body["tracking_credential"]
    third = await seed(auth_db, "water_supply")
    async with auth_db() as s:
        ids = dict((await s.execute(select(Complaint.reference, Complaint.id))).all())
    members = [mine, guest_ref, third.reference]
    inc = await incident(auth_db, [], ["water_supply"])
    async with auth_db() as s:
        for r in members:
            await repo.add_membership(s, incident_id=inc.id, complaint_id=ids[r], source="seed", reason="seed")
        await s.commit()

    for headers, ref in ((owner, mine), ({"Authorization": f"Guest {credential}"}, guest_ref)):
        response = await client.get(f"/api/v1/complaints/{ref}", headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["incident_reference"] == inc.reference
        assert [k for k in body if "incident" in k] == ["incident_reference"]
        for other in set(members) - {ref}:
            assert other not in response.text
        assert "candidate" not in response.text and "centroid" not in response.text
    listing = await client.get("/api/v1/complaints/mine", headers=owner)
    assert [i["reference"] for i in listing.json()["items"]] == [mine]
    assert guest_ref not in listing.text and third.reference not in listing.text

    for headers, ref in ((stranger, mine), (stranger, guest_ref), ({"Authorization": f"Guest {credential}"}, mine),
                         ({"Authorization": f"Guest {credential}"}, third.reference), ({}, mine)):
        response = await client.get(f"/api/v1/complaints/{ref}", headers=headers)
        assert response.status_code in (401, 404), (ref, response.status_code)
        assert inc.reference not in response.text
    # Citizens never reach staff incident views, even with the incident reference.
    assert (await client.get(f"/api/v1/incidents/{inc.reference}", headers=owner)).status_code == 403


# ------------------------------------------------------------------ #
# Mandatory reasons
# ------------------------------------------------------------------ #

BAD_REASONS = [{}, {"reason": None}, {"reason": ""}, {"reason": "   "}, {"reason": "\t\n "}, {"reason": "x" * 501},
               {"reason": 42}]


async def test_missing_blank_or_oversized_reasons_are_rejected(client, auth_db):
    w = await water_world(auth_db)
    _, admin = await staff(client, auth_db, "admin.reasons@example.test", "admin")
    extra = {
        "merge": {"target_reference": w.other.reference},
        "split": {"complaint_references": [w.members[0].reference], "mode": "standalone"},
    }
    for method, path, body in staff_calls(w):
        if method != "POST":
            continue
        fields = extra.get(path.rsplit("/", 1)[-1], {})
        for bad in BAD_REASONS:
            response = await client.post(path, json={**fields, **bad}, headers=admin)
            assert response.status_code == 422, (path, bad, response.status_code)
            assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    await assert_unchanged(auth_db, w)
    assert await count(auth_db, ProcessingJob) == 0
    # Exactly 500 characters is accepted.
    ok = await client.post(f"/api/v1/correlations/{w.cand.id}/reject", json={"reason": "y" * 500}, headers=admin)
    assert ok.status_code == 200 and ok.json()["candidate"]["decision_reason"] == "y" * 500


# ------------------------------------------------------------------ #
# Idempotent decisions and audit (Requirements 3.6, 4.4)
# ------------------------------------------------------------------ #


async def test_decisions_are_final_and_single_use(client, auth_db):
    a = await seed(auth_db, "water_supply")
    b = await seed(auth_db, "water_supply", east_m=10)
    c = await seed(auth_db, "water_supply", east_m=400)
    d = await seed(auth_db, "water_supply", east_m=410)
    first = await candidate(auth_db, b, a, ("water_supply", "water_supply"))
    second = await candidate(auth_db, d, c, ("water_supply", "water_supply"))
    _, official = await staff(client, auth_db, "w.off.final@example.test", "official", WATER_ID)

    assert (await client.post(f"/api/v1/correlations/{first.id}/approve", json=REASON,
                              headers=official)).status_code == 200
    for action in ("approve", "reject"):
        again = await client.post(f"/api/v1/correlations/{first.id}/{action}", json=REASON, headers=official)
        assert again.status_code == 409 and again.json()["error"]["code"] == "CONFLICT"
    assert (await client.post(f"/api/v1/correlations/{second.id}/reject", json=REASON,
                              headers=official)).status_code == 200
    for action in ("approve", "reject"):
        assert (await client.post(f"/api/v1/correlations/{second.id}/{action}", json=REASON,
                                  headers=official)).status_code == 409
    assert await status_of(auth_db, first.id) == "approved" and await status_of(auth_db, second.id) == "rejected"
    assert await count(auth_db, Incident) == 1
    assert await count(auth_db, IncidentComplaint) == 2
    assert await count(auth_db, IncidentEvent, IncidentEvent.event_type == "approved") == 1
    assert await count(auth_db, AuditLog, AuditLog.action_code.like("incident.candidate_%")) == 2


async def test_database_constraints_prevent_duplicates(auth_db):
    a = await seed(auth_db, "water_supply")
    b = await seed(auth_db, "water_supply", east_m=10)
    first = await incident(auth_db, [a], ["water_supply"])
    second = await incident(auth_db, [b], ["water_supply"])
    async with auth_db() as s:
        with pytest.raises(IntegrityError):
            await repo.add_membership(s, incident_id=second.id, complaint_id=a.id, source="seed", reason="dup")
        await s.rollback()
    await candidate(auth_db, b, a, ("water_supply", "water_supply"))
    with pytest.raises(IntegrityError):
        await candidate(auth_db, b, a, ("water_supply", "water_supply"))
    # After removal a new active membership is allowed and history is kept.
    async with auth_db() as s:
        membership = await repo.active_membership(s, a.id)
        await repo.remove_membership(s, membership, reason="moved")
        await repo.add_membership(s, incident_id=second.id, complaint_id=a.id, source="merge", reason="moved")
        await s.commit()
    assert await count(auth_db, IncidentComplaint, IncidentComplaint.complaint_id == a.id) == 2
    assert await count(auth_db, IncidentComplaint, IncidentComplaint.complaint_id == a.id,
                       IncidentComplaint.removed_at.is_(None)) == 1
    assert first.id != second.id


async def test_every_decision_writes_event_and_audit_with_actor_and_reason(client, auth_db):
    a = await seed(auth_db, "water_supply")
    b = await seed(auth_db, "water_supply", east_m=10)
    c = await seed(auth_db, "water_supply", east_m=20)
    d = await seed(auth_db, "water_supply", east_m=30)
    approve_cand = await candidate(auth_db, b, a, ("water_supply", "water_supply"))
    reject_cand = await candidate(auth_db, c, b, ("water_supply", "water_supply"))
    target = await incident(auth_db, [d], ["water_supply"])
    sup_id, sup = await staff(client, auth_db, "w.sup.audit@example.test", "supervisor", WATER_ID)

    ref = (await client.post(f"/api/v1/correlations/{approve_cand.id}/approve", json={"reason": "R-approve"},
                             headers=sup)).json()["incident_reference"]
    assert (await client.post(f"/api/v1/correlations/{reject_cand.id}/reject", json={"reason": "R-reject"},
                              headers=sup)).status_code == 200
    assert (await client.post(f"/api/v1/incidents/{ref}/split", headers=sup, json={
        "complaint_references": [a.reference], "mode": "standalone", "reason": "R-split"})).status_code == 200
    assert (await client.post(f"/api/v1/incidents/{ref}/merge", headers=sup, json={
        "target_reference": target.reference, "reason": "R-merge"})).status_code == 200

    expected = {"incident.candidate_approved": "R-approve", "incident.candidate_rejected": "R-reject",
                "incident.split": "R-split", "incident.merged": "R-merge"}
    async with auth_db() as s:
        audits = list(await s.scalars(select(AuditLog).where(AuditLog.action_code.like("incident.%"))))
        events = list(await s.scalars(select(IncidentEvent).where(IncidentEvent.actor_user_id.is_not(None))))
    assert sorted(a.action_code for a in audits) == sorted(expected)
    for entry in audits:
        assert entry.actor_user_id == sup_id and entry.detail["reason"] == expected[entry.action_code]
    by_type = {}
    for e in events:
        assert e.actor_user_id == sup_id and e.actor_type == "user"
        by_type.setdefault(e.event_type, set()).add(e.reason)
    assert by_type["approved"] == {"R-approve"} and by_type["rejected"] == {"R-reject"}
    assert by_type["split"] == {"R-split"} and by_type["merged"] == {"R-merge"}
    assert by_type["created"] == {"R-approve"}


# ------------------------------------------------------------------ #
# Concurrency (separate connections, serialized writers)
# ------------------------------------------------------------------ #


@pytest_asyncio.fixture
async def file_db(app, tmp_path):
    """File SQLite with one connection per session; writers serialize on BEGIN IMMEDIATE."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from app.core.database import Base, get_db
    from app.modules import registry  # noqa: F401
    from app.modules.departments.models import DEPARTMENT_SEED, Department

    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'concurrency.db').as_posix()}",
                                 poolclass=NullPool, connect_args={"timeout": 30})

    @event.listens_for(engine.sync_engine, "connect")
    def _connect(dbapi_connection, _record):
        dbapi_connection.isolation_level = None  # let SQLAlchemy emit BEGIN

    @event.listens_for(engine.sync_engine, "begin")
    def _begin(connection):
        connection.exec_driver_sql("BEGIN IMMEDIATE")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        session.add_all(Department(id=i, code=c, name=n) for i, c, n in DEPARTMENT_SEED)
        await session.commit()

    async def override_get_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield factory
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


async def test_concurrent_approvals_produce_exactly_one_grouping(client, file_db):
    a = await seed(file_db, "water_supply")
    b = await seed(file_db, "water_supply", east_m=10)
    cand = await candidate(file_db, b, a, ("water_supply", "water_supply"))
    _, one = await staff(client, file_db, "w.off.race1@example.test", "official", WATER_ID)
    _, two = await staff(client, file_db, "w.off.race2@example.test", "official", WATER_ID)
    _, admin = await staff(client, file_db, "admin.race@example.test", "admin")

    url = f"/api/v1/correlations/{cand.id}/approve"
    responses = await asyncio.gather(*(client.post(url, json=REASON, headers=h) for h in (one, two, admin, one)),
                                     client.post(f"/api/v1/correlations/{cand.id}/reject", json=REASON, headers=two))
    codes = sorted(r.status_code for r in responses)
    assert codes == [200, 409, 409, 409, 409], [r.text for r in responses]
    winner = next(r for r in responses if r.status_code == 200)
    assert await status_of(file_db, cand.id) == winner.json()["candidate"]["status"]
    assert await count(file_db, Incident) == (1 if winner.json()["candidate"]["status"] == "approved" else 0)
    for complaint in (a, b):
        assert await count(file_db, IncidentComplaint, IncidentComplaint.complaint_id == complaint.id,
                           IncidentComplaint.removed_at.is_(None)) <= 1
    assert await count(file_db, AuditLog, AuditLog.action_code.like("incident.candidate_%")) == 1


async def test_concurrent_and_repeated_correlation_runs_do_not_duplicate(file_db):
    a = await seed(file_db, "water_supply", vector=0)
    b = await seed(file_db, "water_supply", east_m=20, hours=1, vector=0)
    c = await seed(file_db, "roads", east_m=10, hours=2, vector=0)

    async def run(complaint_id):
        async with file_db() as s:
            return await correlate_complaint(s, complaint_id, config=CFG)

    results = await asyncio.gather(*(run(cid) for cid in (b.id, b.id, c.id, b.id, c.id)), return_exceptions=True)
    assert not [r for r in results if isinstance(r, BaseException)], results
    for _ in range(2):  # sequential reruns converge on the same rows
        await run(b.id)
        await run(c.id)

    pairs = await count(file_db, CorrelationCandidate)
    async with file_db() as s:
        rows = (await s.execute(select(CorrelationCandidate.complaint_id, CorrelationCandidate.related_complaint_id,
                                       CorrelationCandidate.engine_version))).all()
    unordered = {frozenset((x, y)) for x, y, _ in rows}
    assert pairs == len(rows) == len(unordered) == 3  # one row per unordered pair
    for complaint in (a, b, c):
        assert await count(file_db, IncidentComplaint, IncidentComplaint.complaint_id == complaint.id,
                           IncidentComplaint.removed_at.is_(None)) <= 1
    assert await count(file_db, Incident) == 1
    assert await count(file_db, IncidentEvent, IncidentEvent.event_type == "auto_grouped") == 1
    assert await count(file_db, AuditLog, AuditLog.action_code == "incident.auto_grouped") == 1


# ------------------------------------------------------------------ #
# Reprocessing (Requirements 5.3, 5.4)
# ------------------------------------------------------------------ #


async def test_reprocess_rejects_active_jobs_and_keeps_reference(client, auth_db):
    complaint = await seed(auth_db, "water_supply")
    sup_id, sup = await staff(client, auth_db, "w.sup.reproc@example.test", "supervisor", WATER_ID)
    url = f"/api/v1/staff/complaints/{complaint.reference.lower()}/reprocess"
    async with auth_db() as s:
        s.add(new_job(CORRELATION_KIND, complaint.id, 1))
        await s.commit()
    busy = await client.post(url, json=REASON, headers=sup)
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "CONFLICT"
    async with auth_db() as s:
        job = await s.scalar(select(ProcessingJob))
        job.status = "succeeded"
        await s.commit()

    before = await count(auth_db, Complaint)
    response = await client.post(url, json={"reason": "Classifier outage resolved."}, headers=sup)
    assert response.status_code == 202, response.text
    assert response.json()["reference"] == complaint.reference
    assert (response.json()["previous_version"], response.json()["analysis_version"]) == (1, 2)
    # The new pipeline job is active: a second request conflicts.
    assert (await client.post(url, json=REASON, headers=sup)).status_code == 409
    assert await count(auth_db, Complaint) == before
    async with auth_db() as s:
        stored = await s.get(Complaint, complaint.id)
        assert stored.reference == complaint.reference and stored.analysis_version == 2
        assert await s.scalar(select(func.count()).select_from(AIAnalysis)
                              .where(AIAnalysis.complaint_id == complaint.id, AIAnalysis.version == 1)) == 1
        audits = list(await s.scalars(select(AuditLog).where(AuditLog.action_code == REPROCESS_ACTION)))
    assert len(audits) == 1 and audits[0].actor_user_id == sup_id
    assert audits[0].detail["reason"] == "Classifier outage resolved."
    assert audits[0].detail["complaint_reference"] == complaint.reference
    assert await count(auth_db, ProcessingJob, ProcessingJob.kind == PIPELINE_KIND) == 1
    assert (await client.post("/api/v1/staff/complaints/CS-2026-ZZZZZZZZ/reprocess", json=REASON,
                              headers=sup)).status_code == 404


async def test_reprocess_is_rate_limited(client, auth_db):
    from app.core.config import get_settings

    complaint = await seed(auth_db, "water_supply")
    _, admin = await staff(client, auth_db, "admin.rate@example.test", "admin")
    limit = get_settings().REPROCESS_MAX_PER_HOUR
    async with auth_db() as s:
        for version in range(2, limit + 2):  # finished reprocess jobs inside the hour
            job = new_job(PIPELINE_KIND, complaint.id, version)
            job.status = "succeeded"
            s.add(job)
        await s.commit()
    response = await client.post(f"/api/v1/staff/complaints/{complaint.reference}/reprocess", json=REASON,
                                 headers=admin)
    assert response.status_code == 429, response.text
    assert int(response.headers["Retry-After"]) >= 1
    async with auth_db() as s:
        assert (await s.get(Complaint, complaint.id)).analysis_version == 1
    assert await count(auth_db, AuditLog, AuditLog.action_code == REPROCESS_ACTION) == 0
