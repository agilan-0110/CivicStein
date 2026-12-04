"""Incident intelligence job (Spec 07): `run_incident_intelligence`.

Flow for one (incident, version):
1. Superseded check: merged incident, missing incident or an older version marks the row
   `superseded` without any provider call.
2. Sanitized Observations and Incident_Context (no provider call).
3. Retrieval, graph traversal and Candidate_Risks (Spec 06 retriever and graph).
4. Deterministic priority.
5. No retrieved chunk and no graph path: `insufficient_evidence`, no model call.
6. Groq reasoning in JSON mode (text only). Retryable provider errors re-raise when this is not
   the final attempt so the job reschedules; otherwise `provider_failed` keeps retrieval, paths,
   Candidate_Risks (template wording) and priority.
7. Citation_Validator, then `complete` (or `insufficient_evidence` when the model abstains);
   earlier rows become `superseded`; incident priority columns are updated. One commit.

Model output is advisory: it is schema validated, its references are checked against the
Evidence_Set and nothing in it can change incident status, membership, approval or tasks.
Logs carry incident id, version, status and error code only.
"""

from __future__ import annotations

import logging
import math
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import utcnow
from app.intelligence.correlation.scoring import haversine_m
from app.intelligence.priority import PriorityInputs, PriorityResult, RiskSignal, compute_priority
from app.intelligence.providers import ProviderError
from app.intelligence.reasoning.context import IncidentContext, build_context, load_members
from app.intelligence.reasoning.evidence import AssembledEvidence, KnowledgeUnavailableError, assemble_evidence
from app.intelligence.reasoning.fingerprint import context_fingerprint, current_knowledge_version
from app.intelligence.reasoning.models import (
    STATUS_COMPLETE,
    STATUS_FAILED,
    STATUS_INSUFFICIENT,
    STATUS_PENDING,
    STATUS_PROVIDER_FAILED,
    STATUS_SUPERSEDED,
    IncidentIntelligence,
)
from app.intelligence.reasoning.prompts import PROMPT_VERSION, REASONING_SYSTEM, build_user_prompt
from app.intelligence.reasoning.schemas import MalformedOutputError, parse_reasoning_output
from app.intelligence.reasoning.validate import validate
from app.modules.incidents.models import INCIDENT_OPEN, Incident

logger = logging.getLogger(__name__)

MODEL_PROVIDER = "groq"
RECURRENCE_WINDOW_DAYS = 365
_EARTH_M_PER_DEG = 111_320.0


def version_from_job_key(key: str) -> int | None:
    """`incident:<id>:intelligence:v<n>` -> n."""
    try:
        return int(key.rsplit(":v", 1)[1])
    except (IndexError, ValueError):
        return None


async def _row(db: AsyncSession, incident_id: uuid.UUID, version: int) -> IncidentIntelligence | None:
    return await db.scalar(select(IncidentIntelligence).where(
        IncidentIntelligence.incident_id == incident_id, IncidentIntelligence.version == version,
    ))


async def prior_incident_count(db: AsyncSession, incident: Incident, radius_m: float, *, now: datetime) -> int | None:
    """Other incidents within 2 x radius of the centroid, sharing a domain, created in the prior 365 days."""
    lat, lon = incident.centroid_latitude, incident.centroid_longitude
    if lat is None or lon is None:
        return None
    distance = 2 * radius_m
    dlat = distance / _EARTH_M_PER_DEG
    dlon = distance / max(1.0, _EARTH_M_PER_DEG * math.cos(math.radians(lat)))
    rows = await db.scalars(select(Incident).where(
        Incident.id != incident.id,
        Incident.created_at >= now - timedelta(days=RECURRENCE_WINDOW_DAYS),
        Incident.centroid_latitude.between(lat - dlat, lat + dlat),
        Incident.centroid_longitude.between(lon - dlon, lon + dlon),
    ).limit(200))
    wanted = set(incident.domains or [])
    count = 0
    for other in rows:
        if incident.merged_into_id is not None and other.id == incident.merged_into_id:
            continue
        if other.merged_into_id == incident.id:  # merged into this incident: same problem, not a recurrence
            continue
        if not wanted.intersection(other.domains or []):
            continue
        if haversine_m(lat, lon, other.centroid_latitude, other.centroid_longitude) <= distance:
            count += 1
    return count


def _priority(ctx: IncidentContext, evidence: AssembledEvidence | None, prior: int | None, settings: Any,
              now: datetime) -> PriorityResult:
    risks = tuple(RiskSignal(r.ref, r.severity_cap, r.consequence_label) for r in (evidence.candidates if evidence else []))  # type: ignore[arg-type]
    return compute_priority(PriorityInputs(
        members=ctx.members, now=now, candidate_risks=risks,
        matched_asset_node_ids=evidence.matched_asset_node_ids if evidence else (),
        prior_incident_count=prior,
    ), settings)


def _apply_priority(incident: Incident, row: IncidentIntelligence, result: PriorityResult) -> None:
    row.priority = result.as_dict()
    if row.version >= int(incident.intelligence_version or 0):  # only the newest version drives list sorting
        incident.priority_score = result.score
        incident.priority_band = result.band
        incident.priority_override = result.override is not None


async def _supersede_older(db: AsyncSession, incident_id: uuid.UUID, version: int) -> None:
    await db.execute(
        update(IncidentIntelligence)
        .where(IncidentIntelligence.incident_id == incident_id, IncidentIntelligence.version < version,
               IncidentIntelligence.status != STATUS_SUPERSEDED)
        .values(status=STATUS_SUPERSEDED, updated_at=utcnow())
        .execution_options(synchronize_session="fetch")
    )


def _finish(row: IncidentIntelligence, status: str, *, error_code: str | None = None) -> None:
    now = utcnow()
    row.status = status
    row.error_code = error_code
    row.completed_at = now
    row.updated_at = now


def _store_evidence(row: IncidentIntelligence, ctx: IncidentContext, evidence: AssembledEvidence,
                    member_versions: list[tuple[Any, int | None]]) -> None:
    knowledge_version = current_knowledge_version()
    row.retrieval = evidence.retrieval_snapshot()
    row.graph_paths = {**evidence.graph_snapshot(), "observations": observation_links(ctx, evidence)}
    row.risks = {**evidence.risks_snapshot(), "items": []}
    row.graph_version = (evidence.graph_version or "")[:80] or None
    row.knowledge_version = knowledge_version[:40]
    row.context_fingerprint = context_fingerprint(
        member_versions, graph_version=evidence.graph_version, knowledge_version=knowledge_version)
    row.limitations = list(dict.fromkeys(evidence.limitations))
    row.prompt_version = PROMPT_VERSION


def observation_links(ctx: IncidentContext, evidence: AssembledEvidence) -> list[dict[str, Any]]:
    """Per Observation: complaint reference, domain and the matched graph nodes whose terms occur in
    that member's server-side text. Only ids are stored, never the text itself."""
    from app.intelligence.embeddings import normalize_text

    out = []
    for obs, member in zip(ctx.observations, ctx.members):
        text = normalize_text(member.local_text or "")
        node_ids = [m["node_id"] for m in evidence.matched_nodes
                    if any(t and t in text for t in m.get("matched_terms", []))]
        out.append({"ref": obs.ref, "complaint_reference": obs.complaint_reference, "domain": obs.domain,
                    "matched_node_ids": node_ids})
    return out


async def run_incident_intelligence(
    db: AsyncSession,
    incident_id: uuid.UUID,
    version: int,
    providers: Any,
    *,
    final_attempt: bool,
    retriever: Any = None,
    graph: Any = None,
    settings: Any = None,
    now: datetime | None = None,
) -> str:
    """Run one intelligence version and commit. Returns the stored status.

    Raises `ProviderError` (retryable, not final) or `KnowledgeUnavailableError` (not final) with
    nothing written, so the job layer rolls back and reschedules.
    """
    if settings is None:
        from app.core.config import get_settings

        settings = get_settings()
    now = now or utcnow()
    row = await _row(db, incident_id, version)
    if row is None:
        logger.info("Intelligence row missing", extra={"incident_id": str(incident_id), "version": version})
        return "missing"
    if row.status != STATUS_PENDING:  # rerun after success: idempotent no-op
        return row.status
    incident = await db.get(Incident, incident_id)
    if incident is None or incident.status != INCIDENT_OPEN or version < int(incident.intelligence_version or 0):
        _finish(row, STATUS_SUPERSEDED)
        row.completed_at = None
        await db.commit()
        return STATUS_SUPERSEDED

    members = await load_members(db, incident.id)
    ctx = build_context(
        members, incident_reference=incident.reference, incident_domains=list(incident.domains or []),
        centroid=(incident.centroid_latitude, incident.centroid_longitude), now=now,
    )
    member_versions = [(m.complaint.id, getattr(m.complaint, "analysis_version", None)) for m in members]
    prior = await prior_incident_count(db, incident, float(settings.CORRELATION_RADIUS_M), now=now)

    try:
        evidence = await assemble_evidence(db, ctx, retriever=retriever, graph=graph, settings=settings)
    except KnowledgeUnavailableError:
        if not final_attempt:
            raise
        row.limitations = [*ctx.limitations, "The knowledge graph was unavailable; no reasoning was attempted."]
        row.context_fingerprint = context_fingerprint(member_versions, graph_version=None,
                                                      knowledge_version=current_knowledge_version())
        _apply_priority(incident, row, _priority(ctx, None, prior, settings, now))
        _finish(row, STATUS_FAILED, error_code="knowledge_unavailable")
        await db.commit()
        _log(incident_id, version, STATUS_FAILED, "knowledge_unavailable")
        return STATUS_FAILED

    _store_evidence(row, ctx, evidence, member_versions)
    _apply_priority(incident, row, _priority(ctx, evidence, prior, settings, now))

    if evidence.insufficient:
        row.limitations = [*row.limitations, "No engineering source excerpt and no curated graph path matched; "
                           "the model was not called."]
        _finish(row, STATUS_INSUFFICIENT)
        await db.commit()
        _log(incident_id, version, STATUS_INSUFFICIENT, None)
        return STATUS_INSUFFICIENT

    reason = getattr(providers, "reason_incident", None)
    row.model_provider = MODEL_PROVIDER
    row.model_name = str(getattr(providers, "reasoning_model", None) or settings.GROQ_REASONING_MODEL)[:80]
    try:
        if reason is None:
            raise ProviderError("not_configured", False)
        user = build_user_prompt(**evidence.prompt_items(ctx))
        output = parse_reasoning_output(await reason(REASONING_SYSTEM, user))
    except ProviderError as exc:
        if exc.retryable and not final_attempt:
            raise
        return await _provider_failed(db, row, exc.code, incident_id, version)
    except MalformedOutputError as exc:
        return await _provider_failed(db, row, exc.code, incident_id, version)

    validated = validate(output, evidence.evidence_set)
    row.hypotheses = [h.model_dump(mode="json") for h in validated.hypotheses]
    row.risks = {**row.risks, "items": [r.model_dump(mode="json") for r in validated.risks],
                 "selected": [r.candidate_ref for r in validated.risks]}
    limitations = list(row.limitations) + list(validated.limitations)
    if validated.abstain:
        limitations.append(f"The model abstained: {validated.abstain_reason or 'insufficient evidence'}")
    row.limitations = list(dict.fromkeys(limitations))
    status = validated.status
    _finish(row, status)
    await _supersede_older(db, incident_id, version)
    await db.commit()
    _log(incident_id, version, status, None)
    return status


async def _provider_failed(db: AsyncSession, row: IncidentIntelligence, code: str, incident_id: uuid.UUID,
                           version: int) -> str:
    row.limitations = [*row.limitations, "The reasoning model was unavailable; deterministic retrieval, graph "
                       "paths, template risks and priority are shown without hypotheses."]
    _finish(row, STATUS_PROVIDER_FAILED, error_code=code[:48])
    await db.commit()
    _log(incident_id, version, STATUS_PROVIDER_FAILED, code)
    return STATUS_PROVIDER_FAILED


async def record_failure(db: AsyncSession, incident_id: uuid.UUID, version: int, code: str) -> None:
    """Final-attempt unexpected error: mark the pending row failed in a fresh transaction."""
    row = await _row(db, incident_id, version)
    if row is None or row.status != STATUS_PENDING:
        return
    _finish(row, STATUS_FAILED, error_code=code[:48])
    await db.commit()
    _log(incident_id, version, STATUS_FAILED, code)


def _log(incident_id: uuid.UUID, version: int, status: str, code: str | None) -> None:
    logger.info("Incident intelligence finished",
                extra={"incident_id": str(incident_id), "version": version, "status": status, "error_code": code})


__all__ = ["prior_incident_count", "record_failure", "run_incident_intelligence", "version_from_job_key"]
