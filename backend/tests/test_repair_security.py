"""Security-relevant task service branches (Spec 12, Requirement 5): assignment scope, evidence validation,
cross-incident evidence references, evidence exceptions, invalid cancellation and task-owner incident access.
All data is synthetic."""

from __future__ import annotations

from sqlalchemy import select

from app.modules.complaints.models import Evidence
from app.modules.users.models import User
from tests.report_helpers import noise_jpeg, store  # noqa: F401 - fixture
from tests.test_repair_workflow import DEPT, LAT, LON, _do, _graph, _incident, _staff


async def _approved(client, auth_db, domains, h):
    inc, complaints = await _incident(auth_db, domains)
    base = f"/api/v1/incidents/{inc.reference}"
    plan = (await client.post(f"{base}/repair-plans", headers=h["admin"])).json()
    r = await client.post(f"{base}/repair-plans/{plan['version']}/approve", headers=h["admin"],
                          json={"reason": "SYNTHETIC approval"})
    assert r.status_code == 200, r.text
    return inc, complaints, await _graph(client, inc.reference, h["admin"])


async def test_assignment_is_limited_to_active_staff_of_the_owning_department(client, auth_db):
    h = await _staff(client, auth_db)
    inc, _, tasks = await _approved(client, auth_db, ["water_supply"], h)
    ref = tasks["inspect_water"]["reference"]
    async with auth_db() as s:
        ids = {u.email.split("@")[0]: u.id for u in await s.scalars(select(User))}
    ok = await client.post(f"/api/v1/tasks/{ref}/assign", headers=h["water_sup"], json={"assignee_id": str(ids["water_off"])})
    assert ok.status_code == 200 and ok.json()["status"] == "assigned"
    for who in ("roads_off", "citizen", "admin"):  # wrong department, citizen, or not department staff
        r = await client.post(f"/api/v1/tasks/{ref}/assign", headers=h["water_sup"], json={"assignee_id": str(ids[who])})
        assert r.status_code == 422, who
    r = await client.post(f"/api/v1/tasks/{ref}/assign", headers=h["water_off"], json={"assignee_id": str(ids["water_off"])})
    assert r.status_code == 403  # officials cannot assign
    async with auth_db() as s:
        (await s.get(User, ids["water_off"])).is_active = False
        await s.commit()
    r = await client.post(f"/api/v1/tasks/{ref}/assign", headers=h["water_sup"], json={"assignee_id": str(ids["water_off"])})
    assert r.status_code == 422  # deactivated staff cannot receive work
    assert (await client.get("/api/v1/tasks/assignees?department=roads", headers=h["water_sup"])).status_code == 403


async def test_evidence_validation_and_cross_incident_reference(client, auth_db, store):  # noqa: F811
    h = await _staff(client, auth_db)
    inc, complaints, tasks = await _approved(client, auth_db, ["water_supply"], h)
    other, other_complaints = await _incident(auth_db, ["roads"])
    ref = tasks["repair_water"]["reference"]
    url = f"/api/v1/tasks/{ref}/evidence"
    bad_coords = await client.post(url, headers=h["water_off"], data={"phase": "after", "latitude": "123", "longitude": "80"},
                                   files={"photo": ("p.jpg", noise_jpeg(1), "image/jpeg")})
    assert bad_coords.status_code == 422
    half = await client.post(url, headers=h["water_off"], data={"phase": "after", "latitude": str(LAT)},
                             files={"photo": ("p.jpg", noise_jpeg(2), "image/jpeg")})
    assert half.status_code == 422
    future = await client.post(url, headers=h["water_off"], data={"phase": "after", "captured_at": "2099-01-01T00:00:00Z"},
                               files={"photo": ("p.jpg", noise_jpeg(3), "image/jpeg")})
    assert future.status_code == 422
    not_image = await client.post(url, headers=h["water_off"], data={"phase": "after"},
                                  files={"photo": ("p.jpg", b"<html>not an image</html>", "image/jpeg")})
    assert not_image.status_code == 422
    neither = await client.post(url, headers=h["water_off"], data={"phase": "before"})
    assert neither.status_code == 422
    assert store.objects == {}  # nothing was stored for rejected uploads

    async with auth_db() as s:
        own = Evidence(complaint_id=complaints[0].id, kind="photo", storage_path="complaints/own.jpg",
                       content_type="image/jpeg", size_bytes=10, sha256="a" * 64)
        foreign = Evidence(complaint_id=other_complaints[0].id, kind="photo", storage_path="complaints/foreign.jpg",
                           content_type="image/jpeg", size_bytes=10, sha256="b" * 64)
        s.add_all([own, foreign])
        await s.commit()
    r = await client.post(url, headers=h["water_off"], data={"phase": "before", "source_evidence_id": str(foreign.id)})
    assert r.status_code == 404  # evidence of another incident cannot be attached (IDOR)
    r = await client.post(url, headers=h["water_off"], data={"phase": "after", "source_evidence_id": str(own.id)})
    assert r.status_code == 422  # complaint photos can only serve as before evidence
    r = await client.post(url, headers=h["water_off"], data={"phase": "before", "source_evidence_id": str(own.id)})
    assert r.status_code == 200 and r.json()["evidence"][0]["from_complaint"] is True
    ev_id = r.json()["evidence"][0]["id"]
    signed = await client.get(f"/api/v1/tasks/{ref}/evidence/{ev_id}/url", headers=h["water_sup"])
    assert signed.status_code == 200 and "complaints/own.jpg" in signed.json()["url"]
    other_task_url = f"/api/v1/tasks/{tasks['inspect_water']['reference']}/evidence/{ev_id}/url"
    assert (await client.get(other_task_url, headers=h["water_sup"])).status_code == 404
    assert (await client.post(url, headers=h["roads_off"], data={"phase": "before", "source_evidence_id": str(own.id)})
            ).status_code == 404  # roads cannot see a water-only incident's task
    assert other.reference != inc.reference


async def test_evidence_exception_and_invalid_cancellation_rules(client, auth_db):
    h = await _staff(client, auth_db)
    inc, _, tasks = await _approved(client, auth_db, ["water_supply"], h)
    base = f"/api/v1/incidents/{inc.reference}"
    insp, rep = tasks["inspect_water"]["reference"], tasks["repair_water"]["reference"]
    for action in ("acknowledge", "start", "submit"):
        await _do(client, insp, action, h["water_off"])
    await _do(client, insp, "verify", h["water_sup"], {"reason": "SYNTHETIC inspection reviewed"})
    await _do(client, rep, "acknowledge", h["water_off"])
    await _do(client, rep, "start", h["water_off"])
    await _do(client, rep, "submit", h["water_off"], expect=409)  # no before/after photos
    await _do(client, rep, "evidence-exception", h["water_off"], {"reason": "x"}, expect=403)
    detail = await _do(client, rep, "evidence-exception", h["water_sup"],
                       {"reason": "SYNTHETIC: excavation flooded, capture unsafe"})
    assert detail["evidence_exception_reason"].startswith("SYNTHETIC")
    await _do(client, rep, "submit", h["water_off"])
    await _do(client, rep, "verify", h["water_sup"], {"reason": "Verified on site notes"})
    vc = (await _graph(client, inc.reference, h["admin"]))["verify_completion"]["reference"]
    # Cancelling a mandatory task as "invalid" never satisfies closure.
    await _do(client, vc, "cancel", h["water_sup"], {"reason": "SYNTHETIC wrong task", "kind": "invalid"})
    check = (await client.get(f"{base}/closure-check", headers=h["water_sup"])).json()
    gates = {g["code"]: g for g in check["gates"]}
    assert check["can_close"] is False and gates["mandatory_tasks_satisfied"]["tasks"] == [vc]
    assert (await client.post(f"{base}/close", headers=h["water_sup"], json={"reason": "try"})).status_code == 409
    await _do(client, vc, "cancel", h["water_sup"], {"reason": "again", "kind": "not_required"}, expect=409)


async def test_supervisor_corrects_departments_before_approval(client, auth_db):
    """AI classified a leak report as roads/drainage; a supervisor adds water supply before approving (audited)."""
    from app.modules.audit.models import AuditLog

    h = await _staff(client, auth_db)
    inc, _ = await _incident(auth_db, ["roads", "drainage"])
    base = f"/api/v1/incidents/{inc.reference}/repair-plans"
    default = (await client.post(base, headers=h["roads_off"])).json()
    assert {s["department"] for s in default["steps"]} == {"roads", "drainage"}
    body = {"departments": ["roads", "drainage", "water_supply"], "reason": "SYNTHETIC: water surfacing seen on site"}
    assert (await client.post(base, headers=h["roads_off"], json=body)).status_code == 403  # officials cannot
    assert (await client.post(base, headers=h["roads_sup"], json={"departments": body["departments"]})).status_code == 422
    assert (await client.post(base, headers=h["roads_sup"], json={**body, "departments": ["bogus"]})).status_code == 422
    r = await client.post(base, headers=h["roads_sup"], json=body)
    assert r.status_code == 201, r.text
    plan = r.json()
    keys = [s["key"] for s in plan["steps"]]
    assert {"inspect_water", "repair_water"} <= set(keys) and plan["version"] == default["version"] + 1
    roads = next(s for s in plan["steps"] if s["key"] == "repair_roads")
    assert "repair_water" in {d["key"] for d in roads["depends_on"]}  # subsurface work first, from templates
    assert plan["basis"]["department_override"]["incident_domains"] == ["drainage", "roads"]
    approved = await client.post(f"{base}/{plan['version']}/approve", headers=h["roads_sup"],
                                 json={"reason": "SYNTHETIC corrected plan reviewed"})
    assert approved.status_code == 200
    queue = (await client.get("/api/v1/tasks", headers=h["water_off"])).json()
    assert {t["title"] for t in queue["items"]} >= {"Inspect suspected underground water leakage"}
    async with auth_db() as s:
        entries = list(await s.scalars(select(AuditLog).where(AuditLog.action_code == "repair_plan.proposed")))
        overrides = [e.detail.get("department_override") for e in entries]
        assert ["drainage", "roads", "water_supply"] in overrides and None in overrides


async def test_task_owning_department_can_view_plan_of_incident_outside_its_domains(client, auth_db):
    """Electricity owns the safety step of a water+streetlights incident without being in its domains."""
    h = await _staff(client, auth_db)
    inc, _, tasks = await _approved(client, auth_db, ["water_supply", "streetlights"], h)
    assert tasks["safety_electrical"]["department"] == "electricity"
    graph = await client.get(f"/api/v1/incidents/{inc.reference}/repair-graph", headers=h["elec_off"])
    assert graph.status_code == 200 and graph.json()["plan_version"] == 1
    assert (await client.get(f"/api/v1/incidents/{inc.reference}/repair-plans", headers=h["elec_off"])).status_code == 200
    # ...but it cannot propose plans, close the incident or read incident details outside its scope.
    assert (await client.post(f"/api/v1/incidents/{inc.reference}/repair-plans", headers=h["elec_off"])).status_code == 404
    assert (await client.get(f"/api/v1/incidents/{inc.reference}", headers=h["elec_off"])).status_code == 404
    safety = tasks["safety_electrical"]["reference"]
    await _do(client, safety, "acknowledge", h["elec_off"])  # safety work starts immediately
    queue = (await client.get("/api/v1/tasks", headers=h["elec_off"])).json()
    assert [t["reference"] for t in queue["items"]] == [safety] and queue["items"][0]["safety"] is True
    assert DEPT["electricity"]  # department seed present
    assert LON
