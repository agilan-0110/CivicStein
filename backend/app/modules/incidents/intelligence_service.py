"""Staff intelligence reads and reanalysis requests (Spec 07, Requirement 7).

Authorization: `service.get_incident` applies department scope (404 out of scope); the router's
`require_roles` rejects citizens and guests. Every response is derived from one stored
Intelligence_Result, so no other incident's data or private evidence can appear.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.exceptions import ConflictError, NotFoundError, TooManyRequestsError
from app.core.timeutil import as_utc, utcnow
from app.intelligence.reasoning.fingerprint import (
    active_member_versions,
    context_fingerprint,
    current_graph_version,
    current_knowledge_version,
)
from app.intelligence.reasoning.models import (
    STATUS_PENDING,
    STATUS_SUPERSEDED,
    TRIGGER_MEMBERSHIP,
    TRIGGER_REANALYSIS,
    IncidentIntelligence,
)
from app.modules.audit import service as audit
from app.modules.audit.models import AuditLog
from app.modules.incidents import service
from app.modules.incidents.intelligence_schemas import (
    CitationRead,
    CitationsResponse,
    GenerateResponse,
    GraphEdgeRead,
    GraphNodeRead,
    GraphResponse,
    HistoryItem,
    HypothesesResponse,
    HypothesisBrief,
    HypothesisRead,
    IntelligenceCounts,
    IntelligenceHistory,
    IntelligenceSummary,
    PriorityResponse,
    PrioritySummary,
    ResolvedRef,
    RiskRead,
    RisksResponse,
)
from app.modules.incidents.models import INCIDENT_OPEN, Incident
from app.workers.models import ProcessingJob
from app.workers.queue import ACTIVE_STATUSES, INTELLIGENCE_KIND, enqueue_incident_intelligence

GENERATE_ACTION = "incident.intelligence_requested"
RATE_WINDOW = timedelta(hours=1)
_VIEWABLE_EXCLUDED = (STATUS_PENDING, STATUS_SUPERSEDED)
_GRAPH_KINDS = {"asset", "symptom", "failure_mechanism", "consequence", "department", "inspection_action",
                "repair_action"}


# ------------------------------------------------------------------ #
# Selection
# ------------------------------------------------------------------ #


async def _rows(db, incident_id: uuid.UUID) -> list[IncidentIntelligence]:
    return list(await db.scalars(select(IncidentIntelligence).where(IncidentIntelligence.incident_id == incident_id)
                                 .order_by(IncidentIntelligence.version.desc())))


def _select(rows: Sequence[IncidentIntelligence], version: int | None) -> IncidentIntelligence | None:
    """Explicit version, else the newest result that has finished (any terminal status but superseded).

    A row marked superseded only because a newer version completed is not shown by default; it can
    still be opened by version number.
    """
    if version is not None:
        for r in rows:
            if r.version == version:
                return r
        raise NotFoundError("Intelligence version not found.")
    for r in rows:
        if r.status not in _VIEWABLE_EXCLUDED:
            return r
    return None


def _state(rows: Sequence[IncidentIntelligence], row: IncidentIntelligence | None) -> str:
    if row is not None:
        return "pending" if row.status in _VIEWABLE_EXCLUDED else row.status
    return "pending" if any(r.status == STATUS_PENDING for r in rows) else "none"


async def _job_status(db, incident_id: uuid.UUID) -> str | None:
    return await db.scalar(select(ProcessingJob.status).where(
        ProcessingJob.incident_id == incident_id, ProcessingJob.kind == INTELLIGENCE_KIND,
        ProcessingJob.status.in_(ACTIVE_STATUSES),
    ).order_by(ProcessingJob.created_at.desc()).limit(1))


async def _load(db, scope: service.StaffScope, reference: str, version: int | None):
    incident = await service.get_incident(db, scope, reference)
    rows = await _rows(db, incident.id)
    row = _select(rows, version)
    return incident, rows, row, _state(rows, row)


async def stale_reasons(db, incident: Incident, rows: Sequence[IncidentIntelligence],
                        row: IncidentIntelligence) -> list[str]:
    reasons: list[str] = []
    newer = [r for r in rows if r.version > row.version]
    if row.is_stale or newer:
        triggers = {r.trigger for r in newer}
        reasons.append("membership_changed" if TRIGGER_MEMBERSHIP in triggers or not triggers
                       else "reanalysis_requested")
    graph_now, knowledge_now = current_graph_version(), current_knowledge_version()
    if row.graph_version and row.graph_version != graph_now:
        reasons.append("graph_version_changed")
    if row.knowledge_version and row.knowledge_version != knowledge_now[:40]:
        reasons.append("knowledge_version_changed")
    if row.context_fingerprint:
        current = context_fingerprint(await active_member_versions(db, incident.id),
                                      graph_version=row.graph_version, knowledge_version=row.knowledge_version)
        if current != row.context_fingerprint and "membership_changed" not in reasons:
            reasons.append("analysis_version_changed")
    return reasons


# ------------------------------------------------------------------ #
# Resolution helpers (stored result only)
# ------------------------------------------------------------------ #


def _citations(row: IncidentIntelligence) -> dict[str, dict[str, Any]]:
    return {c["citation_id"]: c for c in (row.retrieval or {}).get("citations", []) if c.get("citation_id")}


def _chunk_index(row: IncidentIntelligence) -> dict[str, dict[str, Any]]:
    return {c["chunk_id"]: c for c in (row.retrieval or {}).get("citations", []) if c.get("chunk_id")}


def _edges(row: IncidentIntelligence) -> dict[str, dict[str, Any]]:
    return dict((row.graph_paths or {}).get("edges", {}))


def _edge_by_id(row: IncidentIntelligence) -> dict[str, tuple[str, dict[str, Any]]]:
    return {e["edge_id"]: (g, e) for g, e in _edges(row).items()}


def _nodes(row: IncidentIntelligence) -> dict[str, dict[str, Any]]:
    return dict((row.graph_paths or {}).get("nodes", {}))


def _observations(row: IncidentIntelligence) -> list[dict[str, Any]]:
    return list((row.graph_paths or {}).get("observations", []))


def _chunk_ref(ref: dict[str, Any], chunks: dict[str, dict[str, Any]]) -> ResolvedRef:
    c = chunks.get(ref.get("underlying_id", ""), {})
    return ResolvedRef(citation_id=ref.get("citation_id") or c.get("citation_id"), underlying_id=ref["underlying_id"],
                       label=c.get("title"), detail={k: c.get(k) for k in ("publisher", "section_path", "page_start",
                                                                            "page_end", "url")} if c else {})


def _edge_ref(ref: dict[str, Any], edges: dict[str, tuple[str, dict[str, Any]]],
              nodes: dict[str, dict[str, Any]]) -> ResolvedRef:
    _, e = edges.get(ref["underlying_id"], (None, {}))
    label = None
    if e:
        src = nodes.get(e["source"], {}).get("label", e["source"])
        dst = nodes.get(e["target"], {}).get("label", e["target"])
        label = f"{src} {e.get('type', '')} {dst}"
    detail = {k: e.get(k) for k in ("type", "source", "target", "verification_status", "conditions")} if e else {}
    return ResolvedRef(citation_id=ref.get("citation_id"), underlying_id=ref["underlying_id"], label=label,
                       detail=detail)


def _obs_ref(ref: dict[str, Any], observations: dict[str, dict[str, Any]]) -> ResolvedRef:
    o = observations.get(ref.get("citation_id") or "", {})
    return ResolvedRef(citation_id=ref.get("citation_id"), underlying_id=ref["underlying_id"],
                       label=ref["underlying_id"], detail={"domain": o.get("domain")} if o else {})


def _risk_items(row: IncidentIntelligence) -> list[RiskRead]:
    risks = row.risks or {}
    chunks = _chunk_index(row)
    items = [RiskRead(
        candidate_ref=r["candidate_ref"], selected_by_model=True, consequence=r["consequence"],
        affected_infrastructure=list(r.get("affected_infrastructure", [])), edge_ids=list(r.get("edge_ids", [])),
        triggering_conditions=list(r.get("triggering_conditions", [])),
        citation_refs=[_chunk_ref(c, chunks) for c in r.get("citation_refs", [])],
        summary=r.get("summary", ""), severity=r["severity"], severity_cap=r["severity_cap"],
        uncertainty=r.get("uncertainty", "high"), uncertainty_note=r.get("uncertainty_note", ""),
        recommended_action=r.get("recommended_action", ""),
    ) for r in risks.get("items", [])]
    selected = {i.candidate_ref for i in items}
    for c in risks.get("candidates", []):
        if c["ref"] in selected:
            continue
        items.append(RiskRead(
            candidate_ref=c["ref"], selected_by_model=False, consequence=c["consequence_label"],
            affected_infrastructure=list(c.get("affected_asset_ids", [])), edge_ids=list(c.get("edge_ids", [])),
            triggering_conditions=list(c.get("conditions", [])),
            citation_refs=[_chunk_ref({"citation_id": None, "underlying_id": cid}, chunks)
                           for cid in c.get("chunk_ids", [])],
            summary=c.get("template_summary", ""), severity=c["severity_cap"], severity_cap=c["severity_cap"],
            uncertainty=c.get("uncertainty", "high"), recommended_action=c.get("template_action", ""),
        ))
    return items


# ------------------------------------------------------------------ #
# Reads
# ------------------------------------------------------------------ #


def _priority_summary(row: IncidentIntelligence | None) -> PrioritySummary | None:
    p = (row.priority if row is not None else None) or None
    if not p:
        return None
    override = p.get("override")
    return PrioritySummary(score=p.get("score"), band=p.get("band"), override=bool(override),
                           safety_message=override.get("message") if override else None)


async def summary(db, scope: service.StaffScope, reference: str, version: int | None = None) -> IntelligenceSummary:
    incident, rows, row, state = await _load(db, scope, reference, version)
    out = IntelligenceSummary(
        incident_reference=incident.reference, state=state, version=row.version if row else None,
        latest_version=int(incident.intelligence_version or 0), job_status=await _job_status(db, incident.id),
    )
    if row is None:
        return out
    risks = _risk_items(row)
    out.is_stale = row.is_stale
    out.stale_reasons = await stale_reasons(db, incident, rows, row)
    out.is_stale = bool(out.stale_reasons)
    out.trigger = row.trigger
    out.generated_at = row.completed_at
    out.model_name = row.model_name
    out.prompt_version = row.prompt_version
    out.graph_version = row.graph_version
    out.knowledge_version = row.knowledge_version
    out.error_code = row.error_code
    out.counts = IntelligenceCounts(
        observations=len(_observations(row)), citations=len(_citations(row)), graph_edges=len(_edges(row)),
        hypotheses=len(row.hypotheses or []), risks=sum(1 for r in risks if r.selected_by_model),
        candidate_risks=len((row.risks or {}).get("candidates", [])),
    )
    out.top_hypotheses = [HypothesisBrief(title=h["title"], evidence_strength=h["evidence_strength"])
                          for h in (row.hypotheses or [])[:3]]
    out.priority = _priority_summary(row)
    out.limitations = list(row.limitations or [])
    return out


async def hypotheses(db, scope: service.StaffScope, reference: str, version: int | None = None) -> HypothesesResponse:
    incident, _, row, state = await _load(db, scope, reference, version)
    items: list[HypothesisRead] = []
    if row is not None:
        chunks, edges, nodes = _chunk_index(row), _edge_by_id(row), _nodes(row)
        observations = {o["ref"]: o for o in _observations(row)}
        for i, h in enumerate(row.hypotheses or [], start=1):
            items.append(HypothesisRead(
                index=i, title=h["title"], mechanism=h["mechanism"], evidence_strength=h["evidence_strength"],
                verification_status=h.get("verification_status", "unverified_hypothesis"),
                observation_refs=[_obs_ref(r, observations) for r in h.get("observation_refs", [])],
                edge_refs=[_edge_ref(r, edges, nodes) for r in h.get("edge_refs", [])],
                citation_refs=[_chunk_ref(r, chunks) for r in h.get("citation_refs", [])],
                contradicting_evidence=list(h.get("contradicting_evidence", [])),
                missing_evidence=list(h.get("missing_evidence", [])),
                recommended_inspections=list(h.get("recommended_inspections", [])),
            ))
    return HypothesesResponse(incident_reference=incident.reference, version=row.version if row else None,
                              state=state, items=items)


async def risks(db, scope: service.StaffScope, reference: str, version: int | None = None) -> RisksResponse:
    incident, _, row, state = await _load(db, scope, reference, version)
    return RisksResponse(
        incident_reference=incident.reference, version=row.version if row else None, state=state,
        rules_version=(row.risks or {}).get("rules_version") if row else None,
        items=_risk_items(row) if row is not None else [],
    )


async def priority(db, scope: service.StaffScope, reference: str, version: int | None = None) -> PriorityResponse:
    incident, _, row, state = await _load(db, scope, reference, version)
    return PriorityResponse(incident_reference=incident.reference, version=row.version if row else None,
                            state=state, priority=(row.priority or None) if row else None)


def build_graph(row: IncidentIntelligence) -> tuple[list[GraphNodeRead], list[GraphEdgeRead]]:
    """Nodes and edges referenced by one stored result plus its Observation nodes."""
    nodes_meta = _nodes(row)
    nodes: dict[str, GraphNodeRead] = {}
    edges: list[GraphEdgeRead] = []

    for node_id, meta in sorted(nodes_meta.items()):
        kind = meta.get("type")
        if kind in _GRAPH_KINDS:
            nodes[node_id] = GraphNodeRead(id=node_id, kind=kind, label=str(meta.get("label") or node_id))

    for o in _observations(row):
        oid = f"obs:{o['ref']}"
        nodes[oid] = GraphNodeRead(id=oid, kind="observation", label=o["complaint_reference"],
                                   detail={"citation_id": o["ref"], "domain": o.get("domain")})
        for target in o.get("matched_node_ids", []):
            if target in nodes:
                edges.append(GraphEdgeRead(id=f"{oid}->{target}", source=oid, target=target, kind="observed"))

    for g, e in sorted(_edges(row).items(), key=lambda kv: int(kv[0][1:])):
        if e["source"] in nodes and e["target"] in nodes:
            edges.append(GraphEdgeRead(
                id=e["edge_id"], source=e["source"], target=e["target"],
                kind="managed_by" if e.get("type") == "MANAGED_BY" else "knowledge", edge_type=e.get("type"),
                citation_id=g, verification_status=e.get("verification_status"),
                detail={k: e.get(k) for k in ("conditions", "explanation", "source_id", "chunk_id", "page_start",
                                              "page_end", "section", "excerpt", "summary")},
            ))
    for m in (row.graph_paths or {}).get("managed_by", []):
        if m["source"] in nodes and m["target"] in nodes:
            edges.append(GraphEdgeRead(id=m["edge_id"], source=m["source"], target=m["target"], kind="managed_by",
                                       edge_type="MANAGED_BY", detail={"department_code": m.get("department_code")}))

    by_edge = _edge_by_id(row)
    for i, h in enumerate(row.hypotheses or [], start=1):
        hid = f"hyp:{i}"
        nodes[hid] = GraphNodeRead(id=hid, kind="hypothesis", label=h["title"],
                                   detail={"evidence_strength": h["evidence_strength"],
                                           "verification_status": h.get("verification_status")})
        targets: list[str] = []
        for ref in h.get("edge_refs", []):
            _, e = by_edge.get(ref["underlying_id"], (None, None))
            if not e:
                continue
            ends = [n for n in (e["source"], e["target"]) if nodes_meta.get(n, {}).get("type") == "failure_mechanism"]
            targets.extend(ends or [e["target"]])
        for t in dict.fromkeys(targets):
            if t in nodes:
                edges.append(GraphEdgeRead(id=f"{hid}->{t}", source=hid, target=t, kind="hypothesis"))

    for r in _risk_items(row):
        rid = f"risk:{r.candidate_ref}"
        consequence = next((c["consequence_node_id"] for c in (row.risks or {}).get("candidates", [])
                            if c["ref"] == r.candidate_ref), None)
        nodes[rid] = GraphNodeRead(id=rid, kind="risk", label=r.consequence,
                                   detail={"severity": r.severity, "severity_cap": r.severity_cap,
                                           "uncertainty": r.uncertainty, "selected_by_model": r.selected_by_model})
        if consequence in nodes:
            edges.append(GraphEdgeRead(id=f"{consequence}->{rid}", source=consequence, target=rid, kind="risk"))
    return list(nodes.values()), edges


async def graph(db, scope: service.StaffScope, reference: str, version: int | None = None) -> GraphResponse:
    incident, _, row, state = await _load(db, scope, reference, version)
    nodes, edges = build_graph(row) if row is not None else ([], [])
    return GraphResponse(incident_reference=incident.reference, version=row.version if row else None, state=state,
                         graph_version=row.graph_version if row else None, nodes=nodes, edges=edges)


async def citations(db, scope: service.StaffScope, reference: str, version: int | None = None) -> CitationsResponse:
    incident, _, row, state = await _load(db, scope, reference, version)
    items: list[CitationRead] = []
    if row is not None:
        cited_by: dict[str, list[str]] = {}
        for i, h in enumerate(row.hypotheses or [], start=1):
            for r in h.get("citation_refs", []):
                cited_by.setdefault(r["underlying_id"], []).append(f"Hypothesis {i}")
        for r in (row.risks or {}).get("items", []):
            for c in r.get("citation_refs", []):
                cited_by.setdefault(c["underlying_id"], []).append(f"Risk {r['candidate_ref']}")
        for c in (row.retrieval or {}).get("citations", []):
            items.append(CitationRead(
                citation_id=c["citation_id"], chunk_id=c["chunk_id"], source_id=c.get("source_id"),
                title=c.get("title"), publisher=c.get("publisher"), url=c.get("url"), domain=c.get("domain"),
                section_path=c.get("section_path"), page_start=c.get("page_start"), page_end=c.get("page_end"),
                excerpt=(c.get("excerpt") or "")[:300], licensing_note=c.get("licensing_note"),
                cited_by=sorted(set(cited_by.get(c["chunk_id"], []))),
            ))
    return CitationsResponse(incident_reference=incident.reference, version=row.version if row else None,
                             state=state, retrieval_status=(row.retrieval or {}).get("status") if row else None,
                             items=items)


async def history(db, scope: service.StaffScope, reference: str) -> IntelligenceHistory:
    incident = await service.get_incident(db, scope, reference)
    rows = await _rows(db, incident.id)
    return IntelligenceHistory(incident_reference=incident.reference, items=[HistoryItem(
        version=r.version, status=r.status, trigger=r.trigger, is_stale=r.is_stale, request_reason=r.request_reason,
        error_code=r.error_code, model_name=r.model_name, created_at=r.created_at, completed_at=r.completed_at,
    ) for r in rows])


# ------------------------------------------------------------------ #
# Reanalysis
# ------------------------------------------------------------------ #


def _retry_after(oldest: datetime | None, now: datetime) -> int:
    if oldest is None:
        return int(RATE_WINDOW.total_seconds())
    return max(1, int((as_utc(oldest) + RATE_WINDOW - now).total_seconds()))


async def _check_rate(db, incident: Incident, actor_id: uuid.UUID, now: datetime) -> None:
    limit = get_settings().INTELLIGENCE_GENERATE_MAX_PER_HOUR
    cutoff = now - RATE_WINDOW
    for condition in (AuditLog.actor_user_id == actor_id,
                      AuditLog.detail["incident"].as_string() == incident.reference):
        n, oldest = (await db.execute(select(func.count(), func.min(AuditLog.occurred_at)).where(
            AuditLog.action_code == GENERATE_ACTION, AuditLog.occurred_at >= cutoff, condition,
        ))).one()
        if n >= limit:
            raise TooManyRequestsError(_retry_after(oldest, now))


async def generate(db, scope: service.StaffScope, reference: str, reason: str) -> GenerateResponse:
    """Queue a new advisory analysis version. Changes no workflow state; audited and rate limited."""
    incident = await service.get_incident(db, scope, reference, lock=True)
    if incident.status != INCIDENT_OPEN:
        raise ConflictError("A merged incident cannot be reanalyzed; open the incident it was merged into.")
    if await _job_status(db, incident.id) is not None:
        raise ConflictError("An analysis is already queued or running for this incident.")
    now = utcnow()
    await _check_rate(db, incident, scope.user.id, now)
    job = await enqueue_incident_intelligence(db, incident, trigger=TRIGGER_REANALYSIS,
                                              requested_by=scope.user.id, reason=reason)
    if job is None:
        raise ConflictError("The analysis could not be queued. Reload and try again.")
    await audit.record(db, action_code=GENERATE_ACTION, actor_user_id=scope.user.id, detail={
        "incident": incident.reference, "version": incident.intelligence_version, "job_id": str(job.id),
        "reason": reason,
    })
    version = int(incident.intelligence_version)
    await db.commit()
    return GenerateResponse(incident_reference=incident.reference, version=version)


# ------------------------------------------------------------------ #
# Overview counts
# ------------------------------------------------------------------ #


async def overview_counts(db, incident_ids: Sequence[uuid.UUID],
                          bands: Sequence[str | None]) -> tuple[dict[str, int], dict[str, int]]:
    band_counts = {"critical": 0, "high": 0, "moderate": 0, "low": 0, "unscored": 0}
    for b in bands:
        band_counts[b if b in band_counts else "unscored"] += 1
    states = {"none": 0, "pending": 0, "complete": 0, "stale": 0, "insufficient_evidence": 0, "failed": 0}
    by_incident: dict[uuid.UUID, list[IncidentIntelligence]] = {i: [] for i in incident_ids}
    if incident_ids:
        for r in await db.scalars(select(IncidentIntelligence).where(
                IncidentIntelligence.incident_id.in_(list(incident_ids)))
                .order_by(IncidentIntelligence.version.desc())):
            by_incident[r.incident_id].append(r)
    for rows in by_incident.values():
        row = _select(rows, None)
        state = _state(rows, row)
        if row is not None and (row.is_stale or any(r.version > row.version for r in rows)):
            state = "stale"
        if state in ("provider_failed", "failed"):
            state = "failed"
        states[state] += 1
    return band_counts, states
