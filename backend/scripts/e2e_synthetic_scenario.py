"""Synthetic end-to-end scenario on the live stack (Spec 12, Requirement 3).

Drives the real FastAPI app in-process (httpx ASGITransport) against the configured database, private
evidence storage and live AI providers, and runs the durable worker between steps:

  complaints (water leak, road damage, waterlogging) -> AI pipeline -> correlation -> authorized grouping
  -> incident intelligence (retrieval + graph + Groq) -> repair plan -> approval -> tasks (dependency
  enforcement, repair photos, independent verification) -> closure -> citizen/guest tracking -> public map.

Every record is labelled "SYNTHETIC E2E". Staff and citizen accounts are created with random in-memory
passwords that are never printed, and are deactivated at the end. Tracking credentials are never printed.
Photos are generated noise images, not real repair evidence. Results (no secrets) are written to
evaluation/results/e2e_synthetic_phase6.json.

Run from backend/:  python -m scripts.e2e_synthetic_scenario
"""

from __future__ import annotations

import asyncio
import io
import json
import secrets
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from PIL import Image

REPO = Path(__file__).resolve().parents[2]
RESULTS = REPO / "evaluation" / "results" / "e2e_synthetic_phase6.json"
VOICE = Path.home() / "civicstein-e2e" / "voice.wav"
TAG = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
# Synthetic demo area; each run moves about 330 m north so runs never correlate with each other.
LAT, LON = 13.04612 + (int(TAG) % 40) * 0.003, 80.25233
LABEL = f"SYNTHETIC E2E {TAG}"
steps: list[dict[str, Any]] = []


def record(n: int, name: str, ok: bool, detail: Any = None) -> bool:
    steps.append({"step": n, "name": name, "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {n:2d}. {name}" + (f" | {detail}" if detail is not None else ""))
    return ok


def photo(seed: int) -> bytes:
    import random

    rnd = random.Random(seed)
    img = Image.new("RGB", (320, 240))
    img.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(320 * 240)])
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    return buf.getvalue()


async def drain(factory, store, providers, *, until, timeout: float = 420.0) -> bool:
    """Run the durable worker until `until()` is true (the running server's worker may also claim jobs)."""
    from app.workers.jobs import run_once

    start = time.monotonic()
    while time.monotonic() - start < timeout:
        if await until():
            return True
        ran = await run_once(factory, store, providers)
        if not ran:
            await asyncio.sleep(3)
    return await until()


async def main() -> int:  # noqa: C901 - linear scenario script
    import httpx
    from sqlalchemy import select, update

    from app.core.database import dispose_engine, get_session_factory
    from app.intelligence.providers import AIProviders
    from app.main import create_app
    from app.core.security import hash_password
    from app.modules.complaints.storage import get_evidence_store
    from app.modules.departments.models import DEPARTMENT_SEED
    from app.modules.users.models import User

    dept = {code: dep_id for dep_id, code, _ in DEPARTMENT_SEED}
    factory, store, providers = get_session_factory(), get_evidence_store(), AIProviders()
    app = create_app()
    user_ids: list[uuid.UUID] = []
    passwords: dict[str, str] = {}

    async def make_user(key: str, role: str, code: str | None) -> str:
        email = f"e2e-{TAG}-{key}@example.invalid"
        passwords[email] = secrets.token_urlsafe(18) + "Aa9!"
        async with factory() as s:
            u = User(email=email, password_hash=hash_password(passwords[email]), display_name=f"{LABEL} {key}",
                     role=role, department_id=dept[code] if code else None, is_active=True)
            s.add(u)
            await s.commit()
            user_ids.append(u.id)
        return email

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://e2e.local", timeout=120) as c:
        async def login(email: str, role: str) -> dict[str, str]:
            portal = {"citizen": "citizen", "admin": "admin"}.get(role, "department")
            r = await c.post("/api/v1/auth/login", json={"email": email, "password": passwords[email], "portal": portal})
            r.raise_for_status()
            return {"Authorization": f"Bearer {r.json()['access_token']}"}

        try:
            roles = {"water_off": ("official", "water_supply"), "water_sup": ("supervisor", "water_supply"),
                     "roads_off": ("official", "roads"), "roads_sup": ("supervisor", "roads"),
                     "drain_off": ("official", "drainage"), "drain_sup": ("supervisor", "drainage"),
                     "citizen": ("citizen", None)}
            h: dict[str, dict[str, str]] = {}
            for key, (role, code) in roles.items():
                h[key] = await login(await make_user(key, role, code), role)

            # 1. Complaint submission (citizen A with voice; guests B and C)
            now = datetime.now(timezone.utc) - timedelta(minutes=1)
            reports = [
                ("A", "Water is leaking from the ground and flowing along the road near the junction.", h["citizen"],
                 0.0, True),
                ("B", "The road surface has sunk and there is a large pothole near the junction.", None, 0.00012, False),
                ("C", "Rain water is standing on the road and the drain beside it looks blocked.", None, -0.0001, False),
            ]
            refs: dict[str, str] = {}
            creds: dict[str, str] = {}
            for i, (who, text, headers, dlon, voice) in enumerate(reports):
                files = {"photo": ("p.jpg", photo(100 + i), "image/jpeg")}
                if voice and VOICE.exists():
                    files["audio"] = ("voice.wav", VOICE.read_bytes(), "audio/wav")
                r = await c.post("/api/v1/complaints", headers=headers or {}, files=files, data={
                    "description": f"{LABEL}: {text}", "language": "en", "latitude": str(LAT),
                    "longitude": str(LON + dlon), "accuracy": "8", "location_source": "device",
                    "captured_at": now.isoformat(), "ai_consent": "true"})
                if r.status_code != 202:
                    record(1, f"submit complaint {who}", False, f"HTTP {r.status_code}")
                    return 1
                refs[who] = r.json()["reference"]
                if r.json().get("tracking_credential"):
                    creds[who] = r.json()["tracking_credential"]
            record(1, "complaint submission", len(refs) == 3, {k: v for k, v in refs.items()})

            async def detail(who: str) -> dict[str, Any]:
                headers = h["citizen"] if who == "A" else {"Authorization": f"Guest {creds[who]}"}
                return (await c.get(f"/api/v1/complaints/{refs[who]}", headers=headers)).json()

            async def analysed() -> bool:
                return all([(await detail(w)).get("status") == "awaiting_review" for w in refs])

            ok = await drain(factory, store, providers, until=analysed)
            details = {w: await detail(w) for w in refs}
            record(2, "evidence verification", ok, {w: sorted((d.get("verification_flags") or {}).keys())
                                                   for w, d in details.items()})
            record(3, "AI classification", all(d.get("ai_status") in ("complete", "partial") for d in details.values()),
                   {w: (d.get("ai_status"), [x.get("domain") for x in d.get("preliminary_categories", [])][:2],
                        d.get("ai", {}).get("steps")) for w, d in details.items()})

            # 4. Correlation candidates (wait for correlation jobs)
            async def candidates() -> list[dict[str, Any]]:
                out = []
                for st in ("proposed", "auto_approved"):
                    r = await c.get(f"/api/v1/correlations?status={st}&page_size=50", headers=h["roads_sup"])
                    out += [x for x in r.json().get("items", []) if {x["complaint"]["reference"],
                            x["related_complaint"]["reference"]} <= set(refs.values())]
                return out

            async def correlated() -> bool:
                return len(await candidates()) >= 1 and all([(await detail(w)).get("status") == "awaiting_review"
                                                            for w in refs])

            await drain(factory, store, providers, until=correlated, timeout=240)
            # give the last correlation job time to finish
            await drain(factory, store, providers, until=lambda: _false_after(10), timeout=12)
            cands = await candidates()
            record(4, "correlation candidates", bool(cands), [(x["status"], round(x["total_score"], 3),
                                                              x["best_domains"]) for x in cands])

            # 5-6. Authorized grouping approval -> one master incident
            sups = {"water_supply": h["water_sup"], "roads": h["roads_sup"], "drainage": h["drain_sup"]}
            for cand in sorted(cands, key=lambda x: -x["total_score"]):
                if cand["status"] != "proposed":
                    continue
                approver = next((sups[d] for d in (cand["best_domains"] or []) if d in sups), h["roads_sup"])
                r = await c.post(f"/api/v1/correlations/{cand['id']}/approve", headers=approver,
                                 json={"reason": f"{LABEL}: nearby water, road and drainage reports"})
                if r.status_code == 409 and "merge" in r.text.lower():
                    pass  # two incidents already exist; handled below by merging
            incident_refs = {d.get("incident_reference") for d in [await detail(w) for w in refs]}
            incident_refs.discard(None)
            if len(incident_refs) > 1:
                first, *rest = sorted(incident_refs)
                for other in rest:
                    await c.post(f"/api/v1/incidents/{other}/merge", headers=h["roads_sup"],
                                 json={"target_reference": first, "reason": f"{LABEL}: same location"})
            incident_refs = {d.get("incident_reference") for d in [await detail(w) for w in refs]} - {None}
            record(5, "authorized grouping approval", len(incident_refs) == 1, sorted(incident_refs))
            if len(incident_refs) != 1:
                return 1
            inc = incident_refs.pop()
            inc_detail = (await c.get(f"/api/v1/incidents/{inc}", headers=h["roads_sup"])).json()
            record(6, "master incident", len(inc_detail.get("complaints", [])) == 3,
                   {"reference": inc, "domains": inc_detail.get("domains"), "members": len(inc_detail.get("complaints", []))})

            # 7-11. Intelligence (hybrid RAG + graph + Groq + validation + priority)
            async def intel_done() -> bool:
                s = (await c.get(f"/api/v1/incidents/{inc}/intelligence", headers=h["roads_sup"])).json()
                return s.get("state") not in ("pending", "none", None)

            await drain(factory, store, providers, until=intel_done, timeout=300)
            summary = (await c.get(f"/api/v1/incidents/{inc}/intelligence", headers=h["roads_sup"])).json()
            cites = (await c.get(f"/api/v1/incidents/{inc}/intelligence/citations", headers=h["roads_sup"])).json()
            hyps = (await c.get(f"/api/v1/incidents/{inc}/intelligence/hypotheses", headers=h["roads_sup"])).json()
            risks = (await c.get(f"/api/v1/incidents/{inc}/intelligence/risks", headers=h["roads_sup"])).json()
            graph = (await c.get(f"/api/v1/incidents/{inc}/intelligence/graph", headers=h["roads_sup"])).json()
            prio = (await c.get(f"/api/v1/incidents/{inc}/intelligence/priority", headers=h["roads_sup"])).json()
            state = summary.get("state")
            record(7, "hybrid RAG retrieval", bool(cites.get("items")) if isinstance(cites, dict) else False,
                   {"state": state, "citations": [(x.get("source_id"), x.get("page_start")) for x in
                                                  (cites.get("items") or [])][:6]})
            record(8, "knowledge graph reasoning", bool(graph.get("edges")),
                   {"nodes": len(graph.get("nodes", [])), "edges": len(graph.get("edges", []))})
            hlist = hyps.get("items", hyps.get("hypotheses", [])) if isinstance(hyps, dict) else []
            record(9, "root cause hypotheses", state == "complete" and bool(hlist),
                   [(x.get("title"), x.get("evidence_strength"), x.get("verification_status")) for x in hlist][:3])
            rlist = risks.get("items", []) if isinstance(risks, dict) else []
            record(10, "conditional cascading risks", bool(rlist),
                   [(x.get("consequence"), x.get("severity"), x.get("selected_by_model")) for x in rlist][:4])
            p = prio.get("priority") or prio
            record(11, "priority calculation", p.get("score") is not None,
                   {"score": p.get("score"), "band": p.get("band"), "override": bool(p.get("override"))})

            # 12-14. Repair plan, approval, tasks
            r = await c.post(f"/api/v1/incidents/{inc}/repair-plans", headers=h["roads_off"])
            plan = r.json()
            record(12, "repair plan proposal", r.status_code == 201,
                   {"version": plan.get("version"), "steps": [s["key"] for s in plan.get("steps", [])]})
            r = await c.post(f"/api/v1/incidents/{inc}/repair-plans/{plan['version']}/approve", headers=h["roads_off"],
                             json={"reason": "official tries"})
            denied = r.status_code == 403
            r = await c.post(f"/api/v1/incidents/{inc}/repair-plans/{plan['version']}/approve", headers=h["drain_sup"],
                             json={"reason": f"{LABEL}: cross-department plan reviewed"})
            record(13, "supervisor approval", r.status_code == 200 and denied, {"official_denied": denied})
            g = (await c.get(f"/api/v1/incidents/{inc}/repair-graph", headers=h["roads_sup"])).json()
            tasks = {t["step_key"]: t for t in g.get("tasks", [])}
            record(14, "department task creation", len(tasks) == len(plan["steps"]),
                   {k: (t["department"], t["status"]) for k, t in tasks.items()})

            # 15. Dependency enforcement
            rr = tasks.get("repair_roads")
            r = await c.post(f"/api/v1/tasks/{rr['reference']}/acknowledge", headers=h["roads_off"], json={}) if rr else None
            record(15, "dependency enforcement", r is not None and r.status_code == 409,
                   {"repair_roads_blocked_by": rr["blocked_by"] if rr else None})

            # 16-17. Evidence and independent verification, in dependency order
            actors = {"water_supply": ("water_off", "water_sup"), "roads": ("roads_off", "roads_sup"),
                      "drainage": ("drain_off", "drain_sup"), "electricity": (None, None), "streetlights": (None, None)}
            evidence_ok, verify_ok, self_verify_blocked = True, True, None
            for _ in range(len(tasks) + 1):
                g = (await c.get(f"/api/v1/incidents/{inc}/repair-graph", headers=h["roads_sup"])).json()
                ready = [t for t in g["tasks"] if t["status"] in ("pending", "assigned")]
                if not ready:
                    break
                for t in ready:
                    off, sup = actors[t["department"]]
                    if off is None:
                        verify_ok = False
                        continue
                    ref = t["reference"]
                    for action in ("acknowledge", "start"):
                        (await c.post(f"/api/v1/tasks/{ref}/{action}", headers=h[off], json={})).raise_for_status()
                    td = (await c.get(f"/api/v1/tasks/{ref}", headers=h[off])).json()
                    for phase, needed in (("before", td["requires_before"]), ("after", td["requires_after"])):
                        if needed:
                            er = await c.post(f"/api/v1/tasks/{ref}/evidence", headers=h[off], files={
                                "photo": ("r.jpg", photo(hash((ref, phase)) % 10_000), "image/jpeg")}, data={
                                "phase": phase, "latitude": str(LAT), "longitude": str(LON), "accuracy": "6",
                                "captured_at": datetime.now(timezone.utc).isoformat(),
                                "notes": f"{LABEL}: generated {phase} image, not a real repair"})
                            evidence_ok &= er.status_code == 200
                    (await c.post(f"/api/v1/tasks/{ref}/submit", headers=h[off],
                                  json={"note": f"{LABEL}: simulated work"})).raise_for_status()
                    if self_verify_blocked is None:
                        self_verify_blocked = (await c.post(f"/api/v1/tasks/{ref}/verify", headers=h[off],
                                                            json={"reason": "self"})).status_code == 403
                    vr = await c.post(f"/api/v1/tasks/{ref}/verify", headers=h[sup],
                                      json={"reason": f"{LABEL}: reviewed generated evidence"})
                    verify_ok &= vr.status_code == 200
            record(16, "repair evidence submission", evidence_ok)
            record(17, "independent verification", verify_ok and bool(self_verify_blocked),
                   {"official_self_verify_denied": self_verify_blocked})

            # 18. Closure
            check = (await c.get(f"/api/v1/incidents/{inc}/closure-check", headers=h["roads_sup"])).json()
            r = await c.post(f"/api/v1/incidents/{inc}/close", headers=h["roads_sup"],
                             json={"reason": f"{LABEL}: all simulated tasks verified"})
            record(18, "authorized incident closure", r.status_code == 200,
                   {"gates": {g_["code"]: g_["passed"] for g_ in check.get("gates", [])}, "http": r.status_code})

            # 19. Citizen and guest tracking
            tracked = {w: (await detail(w)) for w in refs}
            record(19, "citizen tracking updates", all(d.get("status") == "resolved" and d.get("incident_reference") == inc
                                                      for d in tracked.values()),
                   {w: d.get("status") for w, d in tracked.items()})

            # 20. Public map
            pub = (await c.get(f"/api/v1/public/incidents/{inc}")).json()
            body = json.dumps(pub)
            leaks = [s for s in [*refs.values(), "SYNTHETIC", "e2e-", str(LAT)] if s in body]
            record(20, "sanitized public map", pub.get("public_status") == "resolved" and not leaks,
                   {"public_status": pub.get("public_status"), "lat": pub.get("latitude"), "leaks": leaks})
        finally:
            async with factory() as s:
                if user_ids:
                    await s.execute(update(User).where(User.id.in_(user_ids)).values(is_active=False))
                    await s.commit()
                    active = await s.scalar(select(User.id).where(User.id.in_(user_ids), User.is_active.is_(True)))
                    print("synthetic accounts deactivated:", active is None)
            await dispose_engine()
    RESULTS.write_text(json.dumps({"label": LABEL, "synthetic": True,
                                   "note": "Generated images and simulated repairs; not real municipal work.",
                                   "steps": steps}, indent=2, default=str) + "\n", encoding="utf-8")
    print("wrote", RESULTS)
    return 0 if all(s["ok"] for s in steps) and len(steps) == 20 else 1


_deadline: dict[str, float] = {}


async def _false_after(seconds: float) -> bool:
    start = _deadline.setdefault("t", time.monotonic())
    if time.monotonic() - start >= seconds:
        _deadline.clear()
        return True
    return False


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
