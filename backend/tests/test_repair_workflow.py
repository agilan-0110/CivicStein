"""Repair plans, department tasks, evidence, closure and public map (Specs 08 to 10).

All data is synthetic. The main test walks the demo incident (water leakage, road
damage and waterlogging) from proposed plan to verified closure and checks
authorization, dependency enforcement, closure gates, citizen tracking and public privacy
along the way.
"""

from __future__ import annotations

import asyncio
import itertools
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.modules.audit.models import AuditLog
from app.modules.complaints.models import Complaint
from app.modules.departments.models import DEPARTMENT_SEED
from app.modules.incidents import repository as repo
from app.modules.incidents.models import Incident
from app.modules.tasks.models import DepartmentTask, RepairPlan, TaskEvent
from tests.auth_helpers import bearer, create_user, login
from tests.report_helpers import noise_jpeg, store  # noqa: F401 - fixture
from tests.test_incidents_security import file_db  # noqa: F401 - fixture

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
DEPT = {code: dep_id for dep_id, code, _ in DEPARTMENT_SEED}
_seq = itertools.count(1)
LAT, LON = 13.08271234, 80.27071234


async def _complaint(factory, domain: str, *, citizen_id=None) -> Complaint:
    n = next(_seq)
    async with factory() as s:
        c = Complaint(reference=f"CS-2026-R{n:07d}", submission_type="citizen" if citizen_id else "guest",
                      citizen_id=citizen_id, description=f"SYNTHETIC DEMO {domain} report {n}.",
                      status="awaiting_review", latitude=LAT + n * 1e-5, longitude=LON, gps_accuracy_m=8.0,
                      received_at=T0 + timedelta(hours=n), ai_status="complete",
                      preliminary_categories=[{"domain": domain, "confidence": 0.9}])
        s.add(c)
        await s.commit()
        return c


async def _incident(factory, domains: list[str], citizen_id=None) -> tuple[Incident, list[Complaint]]:
    complaints = [await _complaint(factory, d, citizen_id=citizen_id if i == 0 else None)
                  for i, d in enumerate(domains)]
    async with factory() as s:
        inc = await repo.create_incident(s, domains=domains, created_by_type="user")
        for c in complaints:
            await repo.add_membership(s, incident_id=inc.id, complaint_id=c.id, source="approved")
        inc.centroid_latitude, inc.centroid_longitude, inc.priority_band = LAT, LON, "high"
        await s.commit()
        return inc, complaints


async def _headers(client, factory, email: str, role: str, dept: str | None = None) -> dict:
    await create_user(factory, email=email, role=role, department_id=DEPT[dept] if dept else None)
    response = await login(client, email)
    assert response.status_code == 200, response.text
    return bearer(response)


async def _staff(client, factory) -> dict[str, dict]:
    spec = {"water_off": ("official", "water_supply"), "water_sup": ("supervisor", "water_supply"),
            "roads_off": ("official", "roads"), "roads_sup": ("supervisor", "roads"),
            "drain_off": ("official", "drainage"), "drain_sup": ("supervisor", "drainage"),
            "elec_off": ("official", "electricity"), "admin": ("admin", None), "citizen": ("citizen", None)}
    return {k: await _headers(client, factory, f"{k}@example.test", role, dept) for k, (role, dept) in spec.items()}


def _by_key(tasks: list[dict]) -> dict[str, dict]:
    return {t["step_key"]: t for t in tasks}


async def _graph(client, ref, h) -> dict[str, dict]:
    r = await client.get(f"/api/v1/incidents/{ref}/repair-graph", headers=h)
    assert r.status_code == 200, r.text
    return _by_key(r.json()["tasks"])


async def _do(client, task_ref, action, h, body=None, expect=200):
    r = await client.post(f"/api/v1/tasks/{task_ref}/{action}", headers=h, json=body if body is not None else {})
    assert r.status_code == expect, (action, r.status_code, r.text)
    return r.json()


async def _photo(client, task_ref, phase, h, seed, expect=200):
    r = await client.post(f"/api/v1/tasks/{task_ref}/evidence", headers=h,
                          data={"phase": phase, "latitude": str(LAT), "longitude": str(LON), "accuracy": "6",
                                "captured_at": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
                                "notes": f"SYNTHETIC {phase} photo"},
                          files={"photo": ("p.jpg", noise_jpeg(seed), "image/jpeg")})
    assert r.status_code == expect, r.text
    return r.json()


async def _run_task(client, ref, actor, verifier, *, photos=False, seed=0):
    await _do(client, ref, "acknowledge", actor)
    await _do(client, ref, "start", actor)
    if photos:
        await _photo(client, ref, "before", actor, seed)
        await _photo(client, ref, "after", actor, seed + 1)
    await _do(client, ref, "submit", actor, {"note": "SYNTHETIC work completed"})
    return await _do(client, ref, "verify", verifier, {"reason": "Reviewed synthetic evidence and notes"})


async def test_demo_incident_from_plan_to_verified_closure(client, auth_db, store):  # noqa: F811
    citizen_id = await create_user(auth_db, email="reporter@example.test", role="citizen")
    citizen = bearer(await login(client, "reporter@example.test"))
    inc, complaints = await _incident(auth_db, ["water_supply", "roads", "drainage"], citizen_id=citizen_id)
    h = await _staff(client, auth_db)
    ref = inc.reference
    base = f"/api/v1/incidents/{ref}"

    # Proposal: any in-scope staff; deterministic, source-referenced, authorizes nothing.
    assert (await client.post(f"{base}/repair-plans", headers=h["citizen"])).status_code == 403
    assert (await client.post(f"{base}/repair-plans")).status_code == 401
    assert (await client.post(f"{base}/repair-plans", headers=h["elec_off"])).status_code == 404
    r = await client.post(f"{base}/repair-plans", headers=h["roads_off"])
    assert r.status_code == 201, r.text
    plan = r.json()
    keys = [s["key"] for s in plan["steps"]]
    assert keys == ["inspect_water", "repair_water", "inspect_drainage", "repair_drainage", "inspect_roads",
                    "repair_roads", "verify_completion"]
    assert plan["cross_department"] is True and "unverified" in plan["note"]
    assert plan["stages"]["inspect_water"] == 0 and plan["stages"]["repair_roads"] == 2
    steps = {s["key"]: s for s in plan["steps"]}
    assert [x["ref"] for x in steps["inspect_water"]["source_refs"]] == ["e-007"]
    assert steps["inspect_roads"]["source_refs"] == []  # no curated inspection node: no invented reference
    assert (await client.get(f"/api/v1/tasks?incident={ref}", headers=h["water_off"])).json()["total"] == 0

    # Approval: supervisor of an involved department or admin; one approval only.
    v = plan["version"]
    approve = {"reason": "SYNTHETIC cross-department plan reviewed"}
    assert (await client.post(f"{base}/repair-plans/{v}/approve", headers=h["roads_off"], json=approve)).status_code == 403
    assert (await client.post(f"{base}/repair-plans/{v}/approve", headers=h["drain_sup"], json={"reason": " "})
            ).status_code == 422
    r = await client.post(f"{base}/repair-plans/{v}/approve", headers=h["drain_sup"], json=approve)
    assert r.status_code == 200, r.text
    assert (await client.post(f"{base}/repair-plans/{v}/approve", headers=h["admin"], json=approve)).status_code == 409
    assert (await client.post(f"{base}/repair-plans", headers=h["roads_off"])).status_code == 409

    tasks = await _graph(client, ref, h["roads_off"])
    assert tasks["inspect_water"]["status"] == "pending" and tasks["repair_water"]["status"] == "blocked"
    assert tasks["repair_roads"]["blocked_by"] and tasks["verify_completion"]["stage"] == 3
    detail = (await client.get(f"/api/v1/complaints/{complaints[0].reference}", headers=citizen)).json()
    assert detail["status"] == "in_repair"

    # Department isolation and role rules.
    water_queue = (await client.get("/api/v1/tasks", headers=h["water_off"])).json()
    assert {t["reference"] for t in water_queue["items"]} == {tasks["inspect_water"]["reference"],
                                                              tasks["repair_water"]["reference"]}
    assert all(t["sla"]["note"].startswith("Demonstration") for t in water_queue["items"])
    assert (await client.get("/api/v1/tasks", headers=h["citizen"])).status_code == 403
    assert (await client.get("/api/v1/tasks", headers={"Authorization": "Guest abc"})).status_code == 401
    wi = tasks["inspect_water"]["reference"]
    assert (await client.get(f"/api/v1/tasks/{wi}", headers=h["elec_off"])).status_code == 404
    await _do(client, wi, "acknowledge", h["roads_off"], expect=403)  # can view, cannot act
    await _do(client, wi, "start", h["water_off"], expect=409)  # pending -> in_progress is not allowed

    # Water: inspection then conditional repair with before/after evidence.
    await _do(client, wi, "acknowledge", h["water_off"])
    await _do(client, wi, "start", h["water_off"])
    await _do(client, wi, "submit", h["water_off"], {"note": "SYNTHETIC: leak confirmed at valve chamber"})
    await _do(client, wi, "verify", h["water_off"], {"reason": "x"}, expect=403)  # officials cannot verify
    await _do(client, wi, "verify", h["water_sup"], {"reason": "Inspection notes reviewed"})
    tasks = await _graph(client, ref, h["roads_off"])
    wr = tasks["repair_water"]["reference"]
    assert tasks["repair_water"]["status"] == "pending"
    await _do(client, wr, "acknowledge", h["water_off"])
    await _do(client, wr, "start", h["water_off"])
    blocked = (await client.post(f"/api/v1/tasks/{wr}/submit", headers=h["water_off"], json={})).json()
    assert blocked["error"]["detail"]["missing_phases"] == ["before", "after"]
    await _photo(client, wr, "before", h["water_off"], 11)
    after = await _photo(client, wr, "after", h["water_off"], 12)
    assert after["evidence"][0]["latitude"] == LAT and "storage_path" not in json.dumps(after)
    ev_id = after["evidence"][1]["id"]
    url = await client.get(f"/api/v1/tasks/{wr}/evidence/{ev_id}/url", headers=h["water_sup"])
    assert url.status_code == 200 and url.json()["expires_in"] <= 300
    assert (await client.get(f"/api/v1/tasks/{wr}/evidence/{ev_id}/url", headers=h["elec_off"])).status_code == 404
    await _do(client, wr, "submit", h["water_off"])
    await _do(client, wr, "reject", h["water_sup"], {"reason": "SYNTHETIC: after photo does not show backfill"})
    await _do(client, wr, "start", h["water_off"])
    await _do(client, wr, "submit", h["water_off"])
    await _do(client, wr, "verify", h["water_sup"], {"reason": "Rework reviewed"})

    # Drainage: inspection finds no obstruction; supervisor cancels the repair as not required.
    tasks = await _graph(client, ref, h["roads_off"])
    await _run_task(client, tasks["inspect_drainage"]["reference"], h["drain_off"], h["drain_sup"])
    dr = tasks["repair_drainage"]["reference"]
    await _do(client, dr, "cancel", h["drain_off"], {"reason": "x", "kind": "not_required"}, expect=403)
    await _do(client, dr, "cancel", h["drain_sup"], {"reason": "SYNTHETIC: drains clear", "kind": "not_required"})

    # Roads: restoration stays blocked until its own inspection is done.
    tasks = await _graph(client, ref, h["roads_off"])
    rr = tasks["repair_roads"]["reference"]
    assert tasks["repair_roads"]["blocked_by"] == [tasks["inspect_roads"]["reference"]]
    await _do(client, rr, "acknowledge", h["roads_off"], expect=409)
    check = (await client.get(f"{base}/closure-check", headers=h["roads_sup"])).json()
    assert check["can_close"] is False
    assert (await client.post(f"{base}/close", headers=h["roads_sup"], json={"reason": "early"})).status_code == 409
    await _run_task(client, tasks["inspect_roads"]["reference"], h["roads_off"], h["roads_sup"])
    await _run_task(client, rr, h["roads_off"], h["roads_sup"], photos=True, seed=21)
    tasks = await _graph(client, ref, h["roads_off"])
    vc = tasks["verify_completion"]["reference"]
    await _do(client, vc, "acknowledge", h["roads_sup"])
    await _do(client, vc, "start", h["roads_sup"])
    await _do(client, vc, "submit", h["roads_sup"])
    await _do(client, vc, "verify", h["roads_sup"], {"reason": "self"}, expect=403)  # needs a different verifier
    await _do(client, vc, "verify", h["admin"], {"reason": "SYNTHETIC final review"})

    # Closure gate passes; only a supervisor of an involved department or admin can close.
    check = (await client.get(f"{base}/closure-check", headers=h["roads_sup"])).json()
    assert check["can_close"] is True, check
    assert check["cancelled_mandatory"] == [dr]
    assert (await client.post(f"{base}/close", headers=h["roads_off"], json={"reason": "done"})).status_code == 403
    closed = await client.post(f"{base}/close", headers=h["roads_sup"], json={"reason": "SYNTHETIC repairs verified"})
    assert closed.status_code == 200, closed.text
    assert closed.json()["cancelled_mandatory"] == [dr] and closed.json()["complaints_updated"] == 3
    assert (await client.post(f"{base}/close", headers=h["roads_sup"], json={"reason": "again"})).status_code == 409
    staff_view = await client.get(base, headers=h["roads_sup"])
    assert staff_view.status_code == 200 and staff_view.json()["status"] == "closed"
    listed = (await client.get("/api/v1/incidents?status=closed", headers=h["roads_sup"])).json()
    assert [i["reference"] for i in listed["items"]] == [ref]

    # Citizen tracking: public-safe progress, same reference, no internal data.
    detail = (await client.get(f"/api/v1/complaints/{complaints[0].reference}", headers=citizen)).json()
    assert detail["status"] == "resolved" and detail["incident_reference"] == ref
    assert [e["to_status"] for e in detail["history"]][-2:] == ["in_repair", "resolved"]
    text = json.dumps(detail)
    assert "TSK-" not in text and "hypothes" not in text.lower()

    # Public map: sanitized and coarse.
    pub = await client.get("/api/v1/public/incidents")
    assert pub.status_code == 200
    item = next(i for i in pub.json()["items"] if i["reference"] == ref)
    assert item["public_status"] == "resolved" and item["report_count"] == 3
    assert item["latitude"] == round(LAT, 3) and item["longitude"] == round(LON, 3)
    body = json.dumps(pub.json()) + json.dumps((await client.get(f"/api/v1/public/incidents/{ref}")).json())
    for forbidden in ("CS-2026-", "TSK-", "SYNTHETIC", "citizen", "email", "priority", "hypothes", "storage",
                      str(LAT), "assignee", "reason"):
        assert forbidden not in body, forbidden

    async with auth_db() as s:
        codes = set(await s.scalars(select(AuditLog.action_code)))
        assert {"repair_plan.approved", "task.verified", "task.cancelled", "task.evidence_added",
                "incident.closed"} <= codes
        assert await s.scalar(select(func.count()).select_from(TaskEvent)) > 20


async def test_plan_revision_rejects_cycles_and_blocked_safety(client, auth_db):
    inc, _ = await _incident(auth_db, ["water_supply", "electricity"])
    h = await _staff(client, auth_db)
    base = f"/api/v1/incidents/{inc.reference}/repair-plans"
    plan = (await client.post(base, headers=h["water_off"])).json()
    assert plan["steps"][0]["key"] == "safety_electrical" and plan["steps"][0]["depends_on"] == []
    steps = plan["steps"]
    cyc = [dict(s) for s in steps]
    cyc[0] = {**cyc[0], "safety": False, "task_type": "inspection", "depends_on": [{"key": "verify_completion",
                                                                                   "kind": "mandatory"}]}
    r = await client.put(f"{base}/{plan['version']}", headers=h["water_sup"], json={"reason": "test", "steps": cyc})
    assert r.status_code == 422 and r.json()["error"]["detail"]["problems"][0]["code"] == "cycle"
    blocked = [dict(s) for s in steps]
    blocked[0] = {**blocked[0], "depends_on": [{"key": "inspect_water", "kind": "mandatory"}]}
    r = await client.put(f"{base}/{plan['version']}", headers=h["water_sup"], json={"reason": "t", "steps": blocked})
    assert r.status_code == 422 and r.json()["error"]["detail"]["problems"][0]["code"] == "safety_blocked"
    # Officials cannot revise; a valid revision becomes a new version and supersedes the old one.
    trimmed = [s for s in steps if s["key"] != "repair_electrical"]
    for s in trimmed:
        s["depends_on"] = [d for d in s["depends_on"] if d["key"] != "repair_electrical"]
    assert (await client.put(f"{base}/{plan['version']}", headers=h["water_off"],
                             json={"reason": "x", "steps": trimmed})).status_code == 403
    r = await client.put(f"{base}/{plan['version']}", headers=h["water_sup"],
                         json={"reason": "SYNTHETIC: no cable work expected", "steps": trimmed})
    assert r.status_code == 200 and r.json()["version"] == plan["version"] + 1
    listed = (await client.get(base, headers=h["water_sup"])).json()
    assert [p["status"] for p in listed["items"]] == ["proposed", "superseded"]
    old = await client.post(f"{base}/{plan['version']}/approve", headers=h["water_sup"], json={"reason": "old"})
    assert old.status_code == 409


async def test_concurrent_approval_and_transition_have_one_winner(client, file_db):
    """Separate connections; writers serialize on BEGIN IMMEDIATE, like PostgreSQL row locks."""
    auth_db = file_db
    inc, _ = await _incident(auth_db, ["water_supply"])
    h = await _staff(client, auth_db)
    base = f"/api/v1/incidents/{inc.reference}/repair-plans"
    plan = (await client.post(base, headers=h["water_off"])).json()
    results = await asyncio.gather(*[
        client.post(f"{base}/{plan['version']}/approve", headers=hd, json={"reason": "race"})
        for hd in (h["water_sup"], h["admin"], h["water_sup"])])
    assert sorted(r.status_code for r in results) == [200, 409, 409]
    async with auth_db() as s:
        assert await s.scalar(select(func.count()).select_from(RepairPlan).where(RepairPlan.status == "approved")) == 1
        assert await s.scalar(select(func.count()).select_from(DepartmentTask)) == 3
    tasks = await _graph(client, inc.reference, h["water_off"])
    ref = tasks["inspect_water"]["reference"]
    results = await asyncio.gather(*[client.post(f"/api/v1/tasks/{ref}/acknowledge", headers=h["water_off"], json={})
                                     for _ in range(3)])
    assert sorted(r.status_code for r in results) == [200, 409, 409]


async def test_public_notice_and_merged_incidents_hidden(client, auth_db):
    inc, _ = await _incident(auth_db, ["drainage", "electricity"])
    h = await _staff(client, auth_db)
    path = f"/api/v1/incidents/{inc.reference}/public-notice"
    body = {"reason": "SYNTHETIC hazard warning", "notice": "Standing water near a street cabinet."}
    assert (await client.put(path, headers=h["drain_off"], json=body)).status_code == 403
    assert (await client.put(path, headers=h["drain_sup"], json=body)).status_code == 200
    pub = (await client.get(f"/api/v1/public/incidents/{inc.reference}")).json()
    assert pub["public_notice"] == body["notice"] and "Keep away" in pub["safety_advice"]
    assert pub["public_status"] == "reported" and pub["milestones"][0]["code"] == "reported"
    async with auth_db() as s:
        other, _ = await _incident(auth_db, ["roads"])
        target = await s.get(Incident, inc.id)
        src = await s.get(Incident, other.id)
        repo.mark_merged(src, target)
        await s.commit()
    assert (await client.get(f"/api/v1/public/incidents/{other.reference}")).status_code == 404
    refs = {i["reference"] for i in (await client.get("/api/v1/public/incidents")).json()["items"]}
    assert inc.reference in refs and other.reference not in refs
    assert (await client.get("/api/v1/public/incidents?status=bogus")).status_code == 422
    # Category filter matches any involved department, not only the primary one.
    for domain in ("drainage", "electricity"):
        listed = (await client.get(f"/api/v1/public/incidents?domain={domain}")).json()["items"]
        assert inc.reference in {i["reference"] for i in listed}, domain
    assert inc.reference not in {i["reference"] for i in
                                 (await client.get("/api/v1/public/incidents?domain=streetlights")).json()["items"]}
