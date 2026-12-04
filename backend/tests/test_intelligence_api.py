"""Staff intelligence API (Spec 07 task 4.1) on SQLite with synthetic data and fakes."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from hypothesis import given, settings, strategies as st
from sqlalchemy import select

from app.intelligence.reasoning.service import run_incident_intelligence
from app.modules.audit.models import AuditLog
from app.modules.complaints.models import Complaint
from app.modules.incidents.intelligence_service import GENERATE_ACTION, build_graph
from app.modules.incidents.models import Incident
from app.workers.models import ProcessingJob
from app.workers.queue import enqueue_incident_intelligence
from tests.auth_helpers import ROADS_ID, WATER_ID, create_user
from tests.intelligence_fakes import FakeReasoningProvider, FakeRetriever, fake_graph
from tests.test_incidents_security import incident, seed, staff

pytestmark = pytest.mark.usefixtures("patched_env")
REASON = {"reason": "Synthetic reanalysis reason."}
SUFFIXES = ("", "/hypotheses", "/risks", "/priority", "/graph", "/citations", "/history")


async def analysed(factory, *, run: bool = True):
    a = await seed(factory, "water_supply", landmark="Near synthetic school")
    b = await seed(factory, "water_supply", east_m=20)
    async with factory() as s:
        for c in (a, b):
            row = await s.get(Complaint, c.id)
            row.ai_consent = True
            row.description = "Water leaking from a burst pipe near the junction."
        await s.commit()
    inc = await incident(factory, [a, b], ["water_supply"])
    async with factory() as s:
        await enqueue_incident_intelligence(s, await s.get(Incident, inc.id))
        await s.commit()
    if run:
        async with factory() as s:
            await run_incident_intelligence(s, inc.id, 1, FakeReasoningProvider(), final_attempt=True,
                                            retriever=FakeRetriever(), graph=fake_graph())
    return inc, (a, b)


async def finish_jobs(factory, inc) -> None:
    async with factory() as s:
        for j in await s.scalars(select(ProcessingJob).where(ProcessingJob.incident_id == inc.id)):
            j.status = "succeeded"
        await s.commit()


def base(inc) -> str:
    return f"/api/v1/incidents/{inc.reference}/intelligence"


async def test_summary_and_detail_endpoints_for_an_in_scope_official(client, auth_db):
    inc, (a, b) = await analysed(auth_db)
    await finish_jobs(auth_db, inc)
    _, h = await staff(client, auth_db, "w-official@example.test", "official", WATER_ID)

    r = await client.get(base(inc), headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "complete" and body["version"] == 1 and body["latest_version"] == 1
    assert body["counts"]["hypotheses"] == 1 and body["counts"]["citations"] == 2
    assert body["counts"]["observations"] == 2 and body["job_status"] is None
    assert body["top_hypotheses"][0]["evidence_strength"] in ("weak", "moderate", "strong")
    assert body["priority"]["label"] == "Heuristic priority, not an official commitment"
    assert any("advisory" in n for n in body["notes"])

    hyps = (await client.get(base(inc) + "/hypotheses", headers=h)).json()
    (hyp,) = hyps["items"]
    assert hyp["badge"] == "Unverified — field inspection required"
    assert hyp["verification_status"] == "unverified_hypothesis"
    assert hyp["citation_refs"][0]["label"].startswith("Synthetic manual")
    assert {o["underlying_id"] for o in hyp["observation_refs"]} == {a.reference, b.reference}

    risks = (await client.get(base(inc) + "/risks", headers=h)).json()
    assert risks["items"][0]["severity"] == "high" and risks["items"][0]["selected_by_model"]
    assert risks["label"].startswith("Scenario-based conditional risk")

    prio = (await client.get(base(inc) + "/priority", headers=h)).json()
    assert set(prio["priority"]["components"]) >= {"severity", "cascading_risk", "public_safety", "waiting_time"}
    assert "affected_population" in prio["priority"]["missing_signals"]

    graph = (await client.get(base(inc) + "/graph", headers=h)).json()
    kinds = {n["kind"] for n in graph["nodes"]}
    assert {"observation", "symptom", "failure_mechanism", "consequence", "hypothesis", "risk"} <= kinds
    ids = {n["id"] for n in graph["nodes"]}
    assert all(e["source"] in ids and e["target"] in ids for e in graph["edges"])
    assert {e["kind"] for e in graph["edges"]} >= {"observed", "knowledge", "hypothesis", "risk"}

    cites = (await client.get(base(inc) + "/citations", headers=h)).json()
    assert [c["citation_id"] for c in cites["items"]] == ["C1", "C2"]
    assert all(len(c["excerpt"]) <= 300 for c in cites["items"])
    assert "Hypothesis 1" in cites["items"][0]["cited_by"]

    hist = (await client.get(base(inc) + "/history", headers=h)).json()
    assert [(i["version"], i["status"]) for i in hist["items"]] == [(1, "complete")]

    # No private fields anywhere in the responses.
    blob = json.dumps([graph, cites, hyps, risks, body])
    for forbidden in (str(a.id), str(a.citizen_id) if a.citizen_id else "zz-none", "13.0827123", "80.2707123",
                      "tracking", "storage_path", "Near synthetic school", "burst pipe near the junction"):
        assert forbidden not in blob


async def test_role_and_scope_matrix(client, auth_db):
    inc, _ = await analysed(auth_db)
    _, roads = await staff(client, auth_db, "r-official@example.test", "official", ROADS_ID)
    _, sup = await staff(client, auth_db, "w-sup@example.test", "supervisor", WATER_ID)
    _, admin = await staff(client, auth_db, "admin-i@example.test", "admin")
    await create_user(auth_db, email="cit-i@example.test", role="citizen")
    from tests.auth_helpers import bearer, login

    citizen = bearer(await login(client, "cit-i@example.test"))
    for suffix in SUFFIXES:
        url = base(inc) + suffix
        assert (await client.get(url, headers=roads)).status_code == 404  # out of scope
        assert (await client.get(url, headers=sup)).status_code == 200
        assert (await client.get(url, headers=admin)).status_code == 200
        assert (await client.get(url, headers=citizen)).status_code == 403
        assert (await client.get(url)).status_code == 401  # guest / unauthenticated
    for headers, code in ((roads, 404), (citizen, 403), ({}, 401)):
        assert (await client.post(base(inc) + "/generate", json=REASON, headers=headers)).status_code == code


async def test_generate_202_409_422_and_audit(client, auth_db):
    inc, _ = await analysed(auth_db)
    user_id, h = await staff(client, auth_db, "w-off2@example.test", "official", WATER_ID)
    # The version-1 job is still queued: 409.
    assert (await client.post(base(inc) + "/generate", json=REASON, headers=h)).status_code == 409
    await finish_jobs(auth_db, inc)
    assert (await client.post(base(inc) + "/generate", json={"reason": "   "}, headers=h)).status_code == 422
    assert (await client.post(base(inc) + "/generate", json={}, headers=h)).status_code == 422

    r = await client.post(base(inc) + "/generate", json=REASON, headers=h)
    assert r.status_code == 202 and r.json() == {"incident_reference": inc.reference, "version": 2,
                                                 "job_status": "queued"}
    summary = (await client.get(base(inc), headers=h)).json()
    assert summary["version"] == 1 and summary["latest_version"] == 2 and summary["job_status"] == "queued"
    assert summary["is_stale"] and "reanalysis_requested" in summary["stale_reasons"]
    async with auth_db() as s:
        entry = await s.scalar(select(AuditLog).where(AuditLog.action_code == GENERATE_ACTION))
        assert entry.actor_user_id == user_id and entry.detail["reason"] == REASON["reason"]
        inc_row = await s.get(Incident, inc.id)
        assert inc_row.status == "open"  # reanalysis changes no workflow state
    assert (await client.post(base(inc) + "/generate", json=REASON, headers=h)).status_code == 409


async def test_generate_rate_limit_429(client, auth_db, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "INTELLIGENCE_GENERATE_MAX_PER_HOUR", 1)
    inc, _ = await analysed(auth_db)
    _, h = await staff(client, auth_db, "w-off3@example.test", "official", WATER_ID)
    await finish_jobs(auth_db, inc)
    assert (await client.post(base(inc) + "/generate", json=REASON, headers=h)).status_code == 202
    await finish_jobs(auth_db, inc)
    r = await client.post(base(inc) + "/generate", json=REASON, headers=h)
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


async def test_merged_incident_generate_is_409_and_reads_work(client, auth_db):
    inc, _ = await analysed(auth_db)
    await finish_jobs(auth_db, inc)
    _, h = await staff(client, auth_db, "admin-m@example.test", "admin")
    other = await incident(auth_db, [await seed(auth_db, "water_supply", east_m=40)], ["water_supply"])
    r = await client.post(f"/api/v1/incidents/{inc.reference}/merge",
                          json={"target_reference": other.reference, **REASON}, headers=h)
    assert r.status_code == 200, r.text
    assert (await client.post(base(inc) + "/generate", json=REASON, headers=h)).status_code == 409
    assert (await client.get(base(inc), headers=h)).json()["state"] == "complete"


async def test_states_none_pending_and_unknown_version(client, auth_db):
    _, h = await staff(client, auth_db, "admin-s@example.test", "admin")
    bare = await incident(auth_db, [await seed(auth_db, "water_supply", east_m=500)], ["water_supply"])
    body = (await client.get(base(bare), headers=h)).json()
    assert body["state"] == "none" and body["version"] is None
    assert (await client.get(base(bare) + "/graph", headers=h)).json()["nodes"] == []
    pending, _ = await analysed(auth_db, run=False)
    assert (await client.get(base(pending), headers=h)).json()["state"] == "pending"
    assert (await client.get(base(pending) + "?version=9", headers=h)).status_code == 404


async def test_overview_counts_and_priority_sort(client, auth_db):
    inc, _ = await analysed(auth_db)
    _, h = await staff(client, auth_db, "admin-o@example.test", "admin")
    await incident(auth_db, [await seed(auth_db, "water_supply", east_m=900)], ["water_supply"])
    ov = (await client.get("/api/v1/staff/overview", headers=h)).json()
    assert sum(ov["priority_bands"].values()) == ov["active_incidents"] == 2
    assert ov["priority_bands"]["unscored"] == 1
    assert ov["intelligence"]["complete"] == 1 and ov["intelligence"]["none"] == 1
    listed = (await client.get("/api/v1/incidents?sort=priority", headers=h)).json()["items"]
    assert listed[0]["reference"] == inc.reference and listed[0]["priority_band"] is not None
    assert listed[-1]["priority_band"] is None
    assert (await client.get("/api/v1/incidents?sort=bogus", headers=h)).status_code == 422


# Feature: 07-root-cause-risk-priority, Property 17: Responses are scoped to the selected result
_node_types = st.sampled_from(["asset", "symptom", "failure_mechanism", "consequence", "department"])


@st.composite
def _stored_result(draw):
    n = draw(st.integers(1, 10))
    nodes = {f"x:{i}": {"label": f"N{i}", "type": draw(_node_types)} for i in range(n)}
    ids = list(nodes)
    edges = {}
    for k in range(draw(st.integers(0, 10))):
        s_, t_ = draw(st.sampled_from(ids)), draw(st.sampled_from(ids + ["foreign:node"]))
        edges[f"G{k + 1}"] = {"edge_id": f"e-{k + 1:03d}", "type": "MAY_CAUSE", "source": s_, "target": t_,
                              "verification_status": "source_supported", "excerpt": "x" * draw(st.integers(0, 400))}
    obs = [{"ref": f"O{i + 1}", "complaint_reference": f"CS-2026-P{i:07d}", "domain": "roads",
            "matched_node_ids": draw(st.lists(st.sampled_from(ids + ["foreign:other"]), max_size=3))}
           for i in range(draw(st.integers(0, 4)))]
    hyps = [{"title": f"H{i}", "evidence_strength": "weak", "edge_refs": [
        {"citation_id": g, "underlying_id": e["edge_id"]} for g, e in list(edges.items())[:2]]}
        for i in range(draw(st.integers(0, 3)))]
    cands = [{"ref": f"R{i + 1}", "consequence_node_id": draw(st.sampled_from(ids)), "consequence_label": "C",
              "severity_cap": "moderate", "uncertainty": "high"} for i in range(draw(st.integers(0, 3)))]
    return SimpleNamespace(graph_paths={"nodes": nodes, "edges": edges, "observations": obs, "managed_by": []},
                           hypotheses=hyps, risks={"candidates": cands, "items": []}, retrieval={"citations": []})


@settings(max_examples=100, deadline=None)
@given(row=_stored_result())
def test_property_17_graph_scoped_to_selected_result(row) -> None:
    """**Validates: Requirements 7.3, 7.4**"""
    nodes, edges = build_graph(row)
    ids = {n.id for n in nodes}
    allowed = (set(row.graph_paths["nodes"]) | {f"obs:{o['ref']}" for o in row.graph_paths["observations"]}
               | {f"hyp:{i}" for i in range(1, len(row.hypotheses) + 1)}
               | {f"risk:{c['ref']}" for c in row.risks["candidates"]})
    assert ids <= allowed
    assert all(e.source in ids and e.target in ids for e in edges)
    assert "foreign:node" not in ids and "foreign:other" not in ids
    for n in nodes:
        if n.kind == "observation":
            assert set(n.detail) <= {"citation_id", "domain"}
