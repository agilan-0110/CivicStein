"""Live PostgreSQL concurrency for repair orchestration (Spec 12, pre-deployment checkpoint). Opt-in.

Run from backend/:  $env:CIVICSTEIN_LIVE_DB = "1"; .venv\\Scripts\\python.exe -m pytest tests/test_repair_live.py -s -q

Separate sessions on the real database race on plan approval, a task transition and incident closure, so the
row locks (`FOR UPDATE`) and the one-approved-plan index are exercised for real. Rows are committed, labelled
"SYNTHETIC LIVE TEST", placed offshore with 2001 timestamps, and always deleted by id in a `finally` block.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest

from tests.test_correlation_live import (
    BASE_LAT as LAT, LIVE, SYNTHETIC, _add_complaint, _cleanup, _committed_user, _department_ids, _engine,
    _revision,
)

pytestmark = pytest.mark.skipif(not LIVE, reason="Live database checks run only with CIVICSTEIN_LIVE_DB=1.")


async def _outcomes(coros) -> list[str]:
    from app.core.exceptions import AppError

    out = []
    for result in await asyncio.gather(*coros, return_exceptions=True):
        if isinstance(result, AppError):
            out.append(str(result.status_code))
        elif isinstance(result, BaseException):
            raise result
        else:
            out.append("ok")
    return sorted(out)


async def test_live_concurrent_plan_approval_task_transition_and_closure():
    from sqlalchemy import func, select, text
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.modules.incidents import repository as repo
    from app.modules.incidents.service import StaffScope
    from app.modules.tasks import service
    from app.modules.tasks.models import DepartmentTask, RepairPlan

    engine = _engine()
    factory = async_sessionmaker(engine, expire_on_commit=False)
    complaint_ids, incident_ids, user_ids = [], [], []
    try:
        async with factory() as s:
            if (await _revision(s) or "0") < "0009":
                pytest.skip("Database is below revision 0009.")
            depts = await _department_ids(s)
            tag = uuid.uuid4().hex[:6].upper()
            a = await _add_complaint(s, f"CS-2001-LV{tag}A", lat=LAT, east_m=0, hours=0, domain="water_supply", k=None)
            b = await _add_complaint(s, f"CS-2001-LV{tag}B", lat=LAT, east_m=15, hours=1, domain="roads", k=None)
            complaint_ids += [a.id, b.id]
            inc = await repo.create_incident(s, domains=["water_supply", "roads"], created_by_type="user")
            for c in (a, b):
                await repo.add_membership(s, incident_id=inc.id, complaint_id=c.id, source="approved")
            inc.title, inc.centroid_latitude, inc.centroid_longitude = f"{SYNTHETIC} incident", LAT, a.longitude
            await s.commit()
            incident_ids.append(inc.id)
            reference = inc.reference
        water_sup = await _committed_user(factory, "supervisor", depts["water_supply"])
        roads_sup = await _committed_user(factory, "supervisor", depts["roads"])
        water_off = await _committed_user(factory, "official", depts["water_supply"])
        admin = await _committed_user(factory, "admin", None)
        user_ids += [u.id for u in (water_sup, roads_sup, water_off, admin)]
        scopes = {"water_sup": StaffScope(water_sup, "water_supply"), "roads_sup": StaffScope(roads_sup, "roads"),
                  "water_off": StaffScope(water_off, "water_supply"), "admin": StaffScope(admin, None)}

        async def call(fn, *args, **kwargs):
            async with factory() as session:
                return await fn(session, *args, **kwargs)

        plan = await call(service.propose_plan, scopes["water_sup"], reference)
        approvals = await _outcomes([
            call(service.approve_plan, scopes[k], reference, plan.version, f"{SYNTHETIC} race {k}")
            for k in ("water_sup", "roads_sup", "admin")])
        print("concurrent approvals:", approvals)
        assert approvals == ["409", "409", "ok"]
        async with factory() as s:
            assert await s.scalar(select(func.count()).select_from(RepairPlan).where(
                RepairPlan.incident_id == incident_ids[0], RepairPlan.status == "approved")) == 1
            tasks = {t.step_key: t for t in await s.scalars(select(DepartmentTask).where(
                DepartmentTask.incident_id == incident_ids[0]))}
        assert len(tasks) == len(plan.steps)

        insp = tasks["inspect_water"].reference
        transitions = await _outcomes([call(service.transition, scopes["water_off"], insp, "acknowledge")
                                       for _ in range(3)])
        print("concurrent acknowledge:", transitions)
        assert transitions == ["409", "409", "ok"]

        # Finish the plan quickly: inspections complete; conditional repairs cancelled as not required.
        await call(service.transition, scopes["water_off"], insp, "start")
        await call(service.transition, scopes["water_off"], insp, "submit")
        await call(service.transition, scopes["water_sup"], insp, "verify", reason=f"{SYNTHETIC} verified")
        for key in ("repair_water", "inspect_roads", "repair_roads", "verify_completion"):
            await call(service.cancel, scopes["admin"], tasks[key].reference, "not_required", f"{SYNTHETIC} not needed")
        closures = await _outcomes([call(service.close_incident, scopes[k], reference, f"{SYNTHETIC} close {k}")
                                    for k in ("water_sup", "roads_sup")])
        print("concurrent closures:", closures)
        assert closures == ["409", "ok"]
        async with factory() as s:
            row = (await s.execute(text("SELECT status, closed_by_user_id IS NOT NULL FROM incidents WHERE id = :i"),
                                   {"i": incident_ids[0]})).one()
            assert tuple(row) == ("closed", True)
            statuses = set(await s.scalars(text("SELECT status FROM complaints WHERE id = ANY(:c)"),
                                           {"c": complaint_ids}))
            assert statuses == {"resolved"}
    finally:
        counts = await _cleanup(engine, complaint_ids=complaint_ids, incident_ids=incident_ids, user_ids=user_ids)
        print("cleanup:", counts)
        async with engine.connect() as conn:
            from sqlalchemy import text as t

            left = await conn.scalar(t("SELECT count(*) FROM complaints WHERE id = ANY(:c)"), {"c": complaint_ids})
            assert left == 0
        await engine.dispose()
