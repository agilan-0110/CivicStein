"""Incident and correlation decisions for staff (Spec 05, Requirements 4 and 6).

Rules enforced here, server-side:

- Only officials, supervisors and administrators reach these functions.
- Officials and supervisors see incidents and candidates whose domains include
  their department code; anything else looks absent (404). Administrators see all.
- Officials may decide same-category candidates. Cross-category decisions,
  merges, splits and reprocessing need a supervisor of an involved department
  or an administrator (403 otherwise).
- Every approval, rejection, merge and split writes an incident event (when an
  incident is involved) and an audit entry with actor and reason, in the same
  transaction as the change.
- Approval never merges two existing incidents; staff use the merge action.
- Grouping does not establish a root cause or authorize a repair.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

from sqlalchemy import ColumnElement, case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppValidationError, ConflictError, ForbiddenError, NotFoundError
from app.core.timeutil import utcnow as _now
from app.intelligence.correlation.scoring import HEURISTIC_NOTE, haversine_m
from app.intelligence.reprocess import ReprocessResult, reprocess_complaint
from app.modules.audit import service as audit
from app.modules.audit.models import AuditLog
from app.modules.complaints.models import Complaint
from app.modules.departments.models import Department
from app.modules.incidents import repository as repo
from app.modules.incidents.models import (
    INCIDENT_MERGED,
    CorrelationCandidate,
    Incident,
    IncidentComplaint,
    IncidentEvent,
)
from app.modules.incidents.schemas import (
    GROUPING_NOTE,
    CandidateRead,
    ComplaintBrief,
    ComponentRead,
    HistoryEntry,
    IncidentDetail,
    IncidentSummary,
    MemberRead,
    StaffOverview,
)
from app.modules.users.models import User
from app.workers.queue import enqueue_incident_intelligence

STAFF_ROLES = ("official", "supervisor", "admin")
# Incidents list department codes; there are five departments. The bound only
# limits the portable JSON index filter below.
MAX_DOMAINS = 8
EXCERPT_LENGTH = 280
COORD_DECIMALS = 4  # about 11 m of latitude


# ------------------------------------------------------------------ #
# Scope
# ------------------------------------------------------------------ #


@dataclass(frozen=True)
class StaffScope:
    user: User
    department_code: str | None

    @property
    def is_admin(self) -> bool:
        return self.user.role == "admin"

    def sees(self, domains: Iterable[str] | None) -> bool:
        return self.is_admin or (self.department_code is not None and self.department_code in set(domains or ()))

    @property
    def label(self) -> str:
        return "all departments" if self.is_admin else f"department:{self.department_code}"


async def staff_scope(session: AsyncSession, user: User) -> StaffScope:
    if user.role not in STAFF_ROLES:
        raise ForbiddenError()
    code = None
    if user.department_id is not None:
        code = await session.scalar(select(Department.code).where(Department.id == user.department_id))
    if user.role != "admin" and code is None:
        raise ForbiddenError()
    return StaffScope(user=user, department_code=code)


def _incident_scope_filter(scope: StaffScope) -> ColumnElement[bool] | None:
    if scope.is_admin:
        return None
    code = scope.department_code
    return or_(*[Incident.domains[i].as_string() == code for i in range(MAX_DOMAINS)])


def _candidate_scope_filter(scope: StaffScope) -> ColumnElement[bool] | None:
    if scope.is_admin:
        return None
    code = scope.department_code
    return or_(*[CorrelationCandidate.components[("_meta", "best_domains", i)].as_string() == code for i in (0, 1)])


def _require_supervisor(scope: StaffScope) -> None:
    if scope.user.role not in ("supervisor", "admin"):
        raise ForbiddenError("A supervisor of an involved department or an administrator is required.")


# ------------------------------------------------------------------ #
# Sanitized views
# ------------------------------------------------------------------ #


def _round(value: float | None, digits: int = COORD_DECIMALS) -> float | None:
    return None if value is None else round(float(value), digits)


def complaint_domain(c: Complaint) -> str | None:
    cats = c.preliminary_categories or []
    first = cats[0] if cats else None
    domain = first.get("domain") if isinstance(first, dict) else None
    return domain if isinstance(domain, str) else None


def _brief(c: Complaint, centroid: tuple[float | None, float | None] | None = None) -> dict[str, Any]:
    distance = None
    if centroid and None not in centroid and c.latitude is not None and c.longitude is not None:
        distance = round(haversine_m(c.latitude, c.longitude, centroid[0], centroid[1]), -1)  # type: ignore[arg-type]
    text = (c.description or "").strip()
    return dict(
        reference=c.reference, status=c.status, ai_status=c.ai_status, domain=complaint_domain(c),
        description_excerpt=text if len(text) <= EXCERPT_LENGTH else text[: EXCERPT_LENGTH - 1] + "…",
        received_at=c.received_at, latitude=_round(c.latitude), longitude=_round(c.longitude),
        gps_accuracy_m=_round(c.gps_accuracy_m, 0), distance_from_centroid_m=distance,
    )


def _meta(c: CorrelationCandidate) -> dict[str, Any]:
    meta = (c.components or {}).get("_meta")
    return meta if isinstance(meta, dict) else {}


def candidate_domains(c: CorrelationCandidate) -> list[str]:
    best = _meta(c).get("best_domains")
    return [d for d in best if isinstance(d, str)] if isinstance(best, list) else []


def _components(raw: dict[str, Any] | None) -> dict[str, ComponentRead]:
    out: dict[str, ComponentRead] = {}
    for name, value in (raw or {}).items():
        if name.startswith("_") or not isinstance(value, dict):
            continue
        score = value.get("score")
        out[name] = ComponentRead(
            score=score, weight=value.get("weight"), missing=bool(value.get("missing", score is None)),
            explanation=value.get("explanation"),
            evidence=value.get("evidence") if isinstance(value.get("evidence"), dict) else {},
        )
    return out


async def _incident_refs(session: AsyncSession, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    wanted = list(set(ids))
    if not wanted:
        return {}
    rows = await session.execute(select(Incident.id, Incident.reference).where(Incident.id.in_(wanted)))
    return {i: r for i, r in rows.all()}


async def candidate_reads(session: AsyncSession, candidates: Sequence[CorrelationCandidate]) -> list[CandidateRead]:
    ids = {c.complaint_id for c in candidates} | {c.related_complaint_id for c in candidates}
    complaints = {c.id: c for c in await session.scalars(select(Complaint).where(Complaint.id.in_(ids)))} if ids else {}
    members = await repo.active_memberships(session, ids)
    refs = await _incident_refs(session, (m.incident_id for m in members.values()))

    def inc(cid: uuid.UUID) -> str | None:
        m = members.get(cid)
        return refs.get(m.incident_id) if m else None

    out = []
    for c in candidates:
        domains = candidate_domains(c)
        out.append(CandidateRead(
            id=c.id, status=c.status,
            complaint=ComplaintBrief(**_brief(complaints[c.complaint_id])),
            related_complaint=ComplaintBrief(**_brief(complaints[c.related_complaint_id])),
            complaint_incident_reference=inc(c.complaint_id),
            related_incident_reference=inc(c.related_complaint_id),
            total_score=c.total_score, components=_components(c.components), missing=list(c.missing or []),
            best_domains=domains or None, eligible=c.eligible, auto_eligible=c.auto_eligible,
            cross_category=c.cross_category, requires_supervisor=c.cross_category,
            distance_m=_round(c.distance_m, -1), engine_version=c.engine_version, rules_version=c.rules_version,
            decided_at=c.decided_at, decision_reason=c.decision_reason, created_at=c.created_at,
            note=HEURISTIC_NOTE,
        ))
    return out


async def _active_counts(session: AsyncSession, incident_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not incident_ids:
        return {}
    rows = await session.execute(
        select(IncidentComplaint.incident_id, func.count())
        .where(IncidentComplaint.incident_id.in_(incident_ids), IncidentComplaint.removed_at.is_(None))
        .group_by(IncidentComplaint.incident_id)
    )
    return {i: n for i, n in rows.all()}


async def _summaries(session: AsyncSession, incidents: Sequence[Incident]) -> list[IncidentSummary]:
    counts = await _active_counts(session, [i.id for i in incidents])
    merged = await _incident_refs(session, (i.merged_into_id for i in incidents if i.merged_into_id))
    return [
        IncidentSummary(
            reference=i.reference, status=i.status, title=i.title,
            domains=list(i.domains or []), primary_domain=i.primary_domain,
            centroid_latitude=_round(i.centroid_latitude), centroid_longitude=_round(i.centroid_longitude),
            active_complaints=counts.get(i.id, 0),
            merged_into_reference=merged.get(i.merged_into_id) if i.merged_into_id else None,
            created_by_type=i.created_by_type, created_at=i.created_at, updated_at=i.updated_at,
            priority_score=i.priority_score, priority_band=i.priority_band,
            priority_override=bool(i.priority_override),
        )
        for i in incidents
    ]


# ------------------------------------------------------------------ #
# Reads
# ------------------------------------------------------------------ #


def _normalize_ref(reference: str) -> str:
    return (reference or "").strip().upper()[:20]


async def get_incident(session: AsyncSession, scope: StaffScope, reference: str, *, lock: bool = False) -> Incident:
    query = select(Incident).where(Incident.reference == _normalize_ref(reference))
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    incident = await session.scalar(query)
    if incident is None or not scope.sees(incident.domains):
        raise NotFoundError("Incident not found.")
    return incident


async def list_incidents(
    session: AsyncSession, scope: StaffScope, *, status: str, domain: str | None, page: int, page_size: int,
    sort: str = "updated",
) -> tuple[list[IncidentSummary], int]:
    conditions: list[Any] = []
    scope_filter = _incident_scope_filter(scope)
    if scope_filter is not None:
        conditions.append(scope_filter)
    if status == "open":
        conditions.append(repo.incident_is_open())
    elif status == "merged":
        conditions.append(Incident.status == INCIDENT_MERGED)
    elif status == "closed":
        conditions.append(Incident.status == "closed")
    if domain:
        conditions.append(or_(*[Incident.domains[i].as_string() == domain for i in range(MAX_DOMAINS)]))
    total = int(await session.scalar(select(func.count()).select_from(Incident).where(*conditions)) or 0)
    if sort == "priority":  # band rank, then score; unscored last
        band_rank = case({"critical": 0, "high": 1, "moderate": 2, "low": 3}, value=Incident.priority_band, else_=4)
        order = (band_rank, case((Incident.priority_score.is_(None), 1), else_=0), Incident.priority_score.desc(),
                 Incident.updated_at.desc(), Incident.id)
    else:
        order = (Incident.updated_at.desc(), Incident.id)
    rows = list(await session.scalars(
        select(Incident).where(*conditions).order_by(*order)
        .offset((page - 1) * page_size).limit(page_size)
    ))
    return await _summaries(session, rows), total


async def incident_members(session: AsyncSession, incident: Incident) -> list[MemberRead]:
    rows = (await session.execute(
        select(IncidentComplaint, Complaint).join(Complaint, Complaint.id == IncidentComplaint.complaint_id)
        .where(IncidentComplaint.incident_id == incident.id, IncidentComplaint.removed_at.is_(None))
        .order_by(IncidentComplaint.created_at, Complaint.reference)
    )).all()
    centroid = (incident.centroid_latitude, incident.centroid_longitude)
    return [MemberRead(**_brief(c, centroid), membership_source=m.source, joined_at=m.created_at) for m, c in rows]


async def incident_detail(session: AsyncSession, scope: StaffScope, reference: str) -> IncidentDetail:
    incident = await get_incident(session, scope, reference)
    (summary,) = await _summaries(session, [incident])
    members = await incident_members(session, incident)
    pending = await _incident_candidates_query(session, incident, status="proposed", count_only=True)
    return IncidentDetail(**summary.model_dump(), complaints=members, pending_candidates=int(pending))


async def _incident_candidates_query(
    session: AsyncSession, incident: Incident, *, status: str | None, count_only: bool = False
):
    member_ids = await repo.active_member_ids(session, incident.id)
    if not member_ids:
        return 0 if count_only else []
    conditions = [or_(CorrelationCandidate.complaint_id.in_(member_ids),
                      CorrelationCandidate.related_complaint_id.in_(member_ids))]
    if status:
        conditions.append(CorrelationCandidate.status == status)
    if count_only:
        return await session.scalar(select(func.count()).select_from(CorrelationCandidate).where(*conditions)) or 0
    return list(await session.scalars(
        select(CorrelationCandidate).where(*conditions)
        .order_by(CorrelationCandidate.total_score.desc(), CorrelationCandidate.id).limit(200)
    ))


async def incident_candidates(
    session: AsyncSession, scope: StaffScope, reference: str, *, status: str | None
) -> list[CandidateRead]:
    incident = await get_incident(session, scope, reference)
    rows = await _incident_candidates_query(session, incident, status=status)
    # A candidate attached to a visible incident is still filtered by its own domains.
    return await candidate_reads(session, [c for c in rows if scope.sees(candidate_domains(c))])


async def list_candidates(
    session: AsyncSession, scope: StaffScope, *, status: str | None, cross_category: bool | None,
    domain: str | None, page: int, page_size: int,
) -> tuple[list[CandidateRead], int]:
    conditions: list[Any] = []
    scope_filter = _candidate_scope_filter(scope)
    if scope_filter is not None:
        conditions.append(scope_filter)
    if status:
        conditions.append(CorrelationCandidate.status == status)
    if cross_category is not None:
        conditions.append(CorrelationCandidate.cross_category.is_(cross_category))
    if domain:
        conditions.append(or_(*[CorrelationCandidate.components[("_meta", "best_domains", i)].as_string() == domain
                                for i in (0, 1)]))
    total = int(await session.scalar(select(func.count()).select_from(CorrelationCandidate).where(*conditions)) or 0)
    rows = list(await session.scalars(
        select(CorrelationCandidate).where(*conditions)
        .order_by(CorrelationCandidate.created_at.desc(), CorrelationCandidate.id)
        .offset((page - 1) * page_size).limit(page_size)
    ))
    return await candidate_reads(session, rows), total


async def _get_candidate(session: AsyncSession, scope: StaffScope, candidate_id: uuid.UUID, *, lock: bool = False):
    query = select(CorrelationCandidate).where(CorrelationCandidate.id == candidate_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    candidate = await session.scalar(query)
    if candidate is None or not scope.sees(candidate_domains(candidate)):
        raise NotFoundError("Correlation candidate not found.")
    return candidate


async def candidate_detail(session: AsyncSession, scope: StaffScope, candidate_id: uuid.UUID) -> CandidateRead:
    (read,) = await candidate_reads(session, [await _get_candidate(session, scope, candidate_id)])
    return read


async def incident_history(session: AsyncSession, scope: StaffScope, reference: str) -> list[HistoryEntry]:
    incident = await get_incident(session, scope, reference)
    events = await session.scalars(
        select(IncidentEvent).where(IncidentEvent.incident_id == incident.id)
        .order_by(IncidentEvent.created_at, IncidentEvent.id)
    )
    items = [
        HistoryEntry(kind="event", type=e.event_type, actor_type=e.actor_type, actor_user_id=e.actor_user_id,
                     reason=e.reason, detail=e.detail or {}, created_at=e.created_at)
        for e in events
    ]
    ref = incident.reference
    audits = await session.scalars(
        select(AuditLog).where(
            AuditLog.action_code.like("incident.%"),
            or_(AuditLog.detail["incident"].as_string() == ref,
                AuditLog.detail["target_incident"].as_string() == ref,
                AuditLog.detail["new_incident"].as_string() == ref),
        ).order_by(AuditLog.occurred_at, AuditLog.id).limit(500)
    )
    for a in audits:
        detail = dict(a.detail or {})
        items.append(HistoryEntry(kind="audit", type=a.action_code, actor_type=a.actor_type,
                                  actor_user_id=a.actor_user_id, reason=detail.pop("reason", None),
                                  detail=detail, created_at=a.occurred_at))
    items.sort(key=lambda h: (h.created_at, h.kind))
    return items


async def overview(session: AsyncSession, scope: StaffScope) -> StaffOverview:
    inc_filter = _incident_scope_filter(scope)
    inc_conditions = [repo.incident_is_open(), IncidentComplaint.removed_at.is_(None)]
    if inc_filter is not None:
        inc_conditions.append(inc_filter)
    base = select(Incident.id).join(IncidentComplaint, IncidentComplaint.incident_id == Incident.id).where(*inc_conditions)
    active_incidents = await session.scalar(select(func.count(func.distinct(Incident.id)))
                                            .select_from(Incident)
                                            .join(IncidentComplaint, IncidentComplaint.incident_id == Incident.id)
                                            .where(*inc_conditions))
    members = await session.scalar(select(func.count()).select_from(base.subquery()))

    cand_filter = _candidate_scope_filter(scope)
    cand_conditions = [cand_filter] if cand_filter is not None else []
    rows = (await session.execute(
        select(CorrelationCandidate.status, CorrelationCandidate.cross_category, func.count())
        .where(*cand_conditions).group_by(CorrelationCandidate.status, CorrelationCandidate.cross_category)
    )).all()
    by_status: dict[str, int] = {}
    pending_cross = 0
    for status, cross, n in rows:
        by_status[status] = by_status.get(status, 0) + n
        if status == "proposed" and cross:
            pending_cross += n
    from app.modules.incidents.intelligence_service import overview_counts  # avoids an import cycle

    open_rows = (await session.execute(
        select(Incident.id, Incident.priority_band)
        .join(IncidentComplaint, IncidentComplaint.incident_id == Incident.id).where(*inc_conditions).distinct()
    )).all()
    bands, states = await overview_counts(session, [r[0] for r in open_rows], [r[1] for r in open_rows])
    return StaffOverview(
        active_incidents=int(active_incidents or 0), complaints_in_active_incidents=int(members or 0),
        pending_proposals=by_status.get("proposed", 0), pending_cross_category=pending_cross,
        auto_grouped=by_status.get("auto_approved", 0), approved=by_status.get("approved", 0),
        rejected=by_status.get("rejected", 0), scope=scope.label, priority_bands=bands, intelligence=states,
    )


# ------------------------------------------------------------------ #
# Decisions
# ------------------------------------------------------------------ #


async def _commit_or_conflict(session: AsyncSession) -> None:
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise ConflictError("A concurrent change conflicted with this request. Reload and try again.") from None


def _check_decider(scope: StaffScope, candidate: CorrelationCandidate) -> None:
    if candidate.cross_category:
        _require_supervisor(scope)  # scope (involved department) was checked on lookup


async def _locked_proposed(session: AsyncSession, scope: StaffScope, candidate_id: uuid.UUID) -> CorrelationCandidate:
    candidate = await _get_candidate(session, scope, candidate_id, lock=True)
    _check_decider(scope, candidate)
    if candidate.status != "proposed":
        raise ConflictError(f"This candidate is already {candidate.status.replace('_', ' ')}.")
    return candidate


async def approve_candidate(
    session: AsyncSession, scope: StaffScope, candidate_id: uuid.UUID, reason: str
) -> tuple[CorrelationCandidate, Incident, bool]:
    try:
        candidate = await _locked_proposed(session, scope, candidate_id)
        actor = scope.user.id
        a_id, b_id = candidate.complaint_id, candidate.related_complaint_id
        complaints = {c.id: c for c in await session.scalars(select(Complaint).where(Complaint.id.in_([a_id, b_id])))}
        member_domains = {cid: complaint_domain(c) for cid, c in complaints.items()}
        domains = candidate_domains(candidate) or [d for d in member_domains.values() if d]
        memberships = await repo.active_memberships(session, [a_id, b_id])
        m_a, m_b = memberships.get(a_id), memberships.get(b_id)
        created = False
        added: list[str] = []
        if m_a and m_b and m_a.incident_id != m_b.incident_id:
            raise ConflictError("Both complaints already belong to different incidents. "
                                "Merging incidents is a separate supervisor action.")
        if m_a or m_b:
            existing = m_a or m_b
            incident = await repo.lock_incident(session, existing.incident_id)  # type: ignore[union-attr]
            if not repo.is_open(incident):
                # Merged incidents hold no active members, so this is a stale read.
                raise ConflictError("The incident changed. Reload and try again.")
            for cid, m in ((a_id, m_a), (b_id, m_b)):
                if m is None:
                    await repo.add_membership(session, incident_id=incident.id, complaint_id=cid,
                                              source="approved", reason=reason, added_by_user_id=actor)
                    added.append(complaints[cid].reference)
        else:
            incident = await repo.create_incident(session, domains=domains, created_by_type="user")
            for cid in (b_id, a_id):
                await repo.add_membership(session, incident_id=incident.id, complaint_id=cid,
                                          source="approved", reason=reason, added_by_user_id=actor)
                added.append(complaints[cid].reference)
            repo.add_event(session, incident_id=incident.id, event_type="created", reason=reason,
                           actor_user_id=actor, candidate_id=candidate.id,
                           detail={"domains": sorted(set(domains)), "via": "candidate_approval"})
            created = True

        candidate.status = "approved"
        candidate.decided_by_user_id = actor
        candidate.decided_at = _now()
        candidate.decision_reason = reason
        detail = {
            "candidate_id": str(candidate.id), "complaint": complaints[a_id].reference,
            "related_complaint": complaints[b_id].reference, "added_complaints": added,
            "cross_category": candidate.cross_category, "total_score": round(candidate.total_score, 4),
            "engine_version": candidate.engine_version, "created_incident": created, "note": GROUPING_NOTE,
        }
        repo.add_event(session, incident_id=incident.id, event_type="approved", reason=reason,
                       actor_user_id=actor, candidate_id=candidate.id, detail=detail)
        await audit.record(session, action_code="incident.candidate_approved", actor_user_id=actor,
                           detail={"incident": incident.reference, "reason": reason, **detail})
        await repo.refresh_incident_summary(session, incident, member_domains=member_domains, extra_domains=domains)
        if added:  # Spec 07: membership changed; same transaction
            await enqueue_incident_intelligence(session, incident)
    except IntegrityError:
        await session.rollback()
        raise ConflictError("A concurrent change conflicted with this approval. Reload and try again.") from None
    except Exception:
        await session.rollback()
        raise
    await _commit_or_conflict(session)
    return candidate, incident, created


async def reject_candidate(
    session: AsyncSession, scope: StaffScope, candidate_id: uuid.UUID, reason: str
) -> tuple[CorrelationCandidate, str | None]:
    try:
        candidate = await _locked_proposed(session, scope, candidate_id)
        actor = scope.user.id
        ids = [candidate.complaint_id, candidate.related_complaint_id]
        refs = dict((await session.execute(select(Complaint.id, Complaint.reference).where(Complaint.id.in_(ids)))).all())
        candidate.status = "rejected"
        candidate.decided_by_user_id = actor
        candidate.decided_at = _now()
        candidate.decision_reason = reason
        memberships = await repo.active_memberships(session, ids)
        incident_ids = sorted({m.incident_id for m in memberships.values()}, key=str)
        incident_refs = await _incident_refs(session, incident_ids)
        detail = {"candidate_id": str(candidate.id), "complaint": refs.get(ids[0]),
                  "related_complaint": refs.get(ids[1]), "cross_category": candidate.cross_category,
                  "engine_version": candidate.engine_version}
        # Rejection changes no membership. The event is attached to any incident
        # either complaint belongs to; the audit entry is always written.
        for iid in incident_ids:
            repo.add_event(session, incident_id=iid, event_type="rejected", reason=reason,
                           actor_user_id=actor, candidate_id=candidate.id, detail=detail)
        primary = incident_refs.get(incident_ids[0]) if incident_ids else None
        await audit.record(session, action_code="incident.candidate_rejected", actor_user_id=actor,
                           detail={"incident": primary, "reason": reason, **detail})
    except Exception:
        await session.rollback()
        raise
    await _commit_or_conflict(session)
    return candidate, primary


async def merge_incidents(
    session: AsyncSession, scope: StaffScope, reference: str, target_reference: str, reason: str
) -> tuple[Incident, Incident, list[str]]:
    try:
        source = await get_incident(session, scope, reference)
        target = await get_incident(session, scope, target_reference)
        _require_supervisor(scope)
        if source.id == target.id:
            raise ConflictError("An incident cannot be merged into itself.")
        # Lock in a stable order so concurrent merges cannot deadlock.
        # populate_existing refreshes `source` and `target` with the locked rows.
        for iid in sorted((source.id, target.id), key=str):
            await repo.lock_incident(session, iid)
        if not repo.is_open(source) or not repo.is_open(target):
            raise ConflictError("One of these incidents has already been merged.")
        actor = scope.user.id
        rows = (await session.execute(
            select(IncidentComplaint, Complaint).join(Complaint, Complaint.id == IncidentComplaint.complaint_id)
            .where(IncidentComplaint.incident_id == source.id, IncidentComplaint.removed_at.is_(None))
            .order_by(IncidentComplaint.created_at, Complaint.reference)
        )).all()
        moved: list[str] = []
        member_domains: dict[uuid.UUID, str | None] = {}
        for membership, complaint in rows:
            await repo.remove_membership(session, membership, reason=f"Merged into {target.reference}: {reason}",
                                         removed_by_user_id=actor)
            await repo.add_membership(session, incident_id=target.id, complaint_id=complaint.id, source="merge",
                                      reason=reason, added_by_user_id=actor)
            moved.append(complaint.reference)
            member_domains[complaint.id] = complaint_domain(complaint)
        repo.mark_merged(source, target)
        await session.flush()
        if await repo.active_member_ids(session, source.id):  # defensive: Requirement 4.6
            raise ConflictError("A concurrent change conflicted with this merge. Reload and try again.")
        detail = {"source_incident": source.reference, "target_incident": target.reference, "moved_complaints": moved}
        repo.add_event(session, incident_id=source.id, event_type="merged", reason=reason, actor_user_id=actor,
                       detail={**detail, "direction": "out"})
        repo.add_event(session, incident_id=target.id, event_type="merged", reason=reason, actor_user_id=actor,
                       detail={**detail, "direction": "in"})
        await audit.record(session, action_code="incident.merged", actor_user_id=actor,
                           detail={"incident": source.reference, "reason": reason, **detail})
        await repo.refresh_incident_summary(session, target, member_domains=member_domains,
                                            extra_domains=source.domains or [])
        # Spec 07: the target's membership changed. The merged source keeps its
        # results read-only; enqueue is a no-op for merged incidents.
        await enqueue_incident_intelligence(session, target)
    except IntegrityError:
        await session.rollback()
        raise ConflictError("A concurrent change conflicted with this merge. Reload and try again.") from None
    except Exception:
        await session.rollback()
        raise
    await _commit_or_conflict(session)
    return source, target, moved


async def split_incident(
    session: AsyncSession, scope: StaffScope, reference: str, complaint_references: list[str], mode: str, reason: str
) -> tuple[Incident, Incident | None, list[str]]:
    try:
        incident = await get_incident(session, scope, reference)
        _require_supervisor(scope)
        await repo.lock_incident(session, incident.id)
        if not repo.is_open(incident):
            raise ConflictError("This incident has been merged; split the target incident instead.")
        refs = list(dict.fromkeys(_normalize_ref(r) for r in complaint_references if r and r.strip()))
        if not refs:
            raise AppValidationError("Choose at least one complaint to split.")
        rows = (await session.execute(
            select(IncidentComplaint, Complaint).join(Complaint, Complaint.id == IncidentComplaint.complaint_id)
            .where(IncidentComplaint.incident_id == incident.id, IncidentComplaint.removed_at.is_(None),
                   Complaint.reference.in_(refs))
        )).all()
        if len(rows) != len(refs):
            raise AppValidationError("Every complaint to split must be an active member of this incident.")
        remaining = len(await repo.active_member_ids(session, incident.id)) - len(rows)
        if remaining < 1:
            raise AppValidationError("At least one complaint must remain in the incident.")
        actor = scope.user.id
        removed: list[str] = []
        for membership, complaint in sorted(rows, key=lambda r: r[1].reference):
            await repo.remove_membership(session, membership, reason=f"Split: {reason}", removed_by_user_id=actor)
            removed.append(complaint.reference)
        new_incident: Incident | None = None
        if mode == "new_incident":
            member_domains = {c.id: complaint_domain(c) for _, c in rows}
            domains = sorted({d for d in member_domains.values() if d}) or list(incident.domains or [])
            new_incident = await repo.create_incident(session, domains=domains, created_by_type="user")
            for _, complaint in rows:
                await repo.add_membership(session, incident_id=new_incident.id, complaint_id=complaint.id,
                                          source="split", reason=reason, added_by_user_id=actor)
            repo.add_event(session, incident_id=new_incident.id, event_type="created", reason=reason,
                           actor_user_id=actor, detail={"split_from": incident.reference, "complaints": removed})
            repo.add_event(session, incident_id=new_incident.id, event_type="split", reason=reason,
                           actor_user_id=actor, detail={"split_from": incident.reference, "complaints": removed,
                                                        "direction": "in"})
            await repo.refresh_incident_summary(session, new_incident, member_domains=member_domains)
        detail = {"removed_complaints": removed, "mode": mode,
                  "new_incident": new_incident.reference if new_incident else None}
        repo.add_event(session, incident_id=incident.id, event_type="split", reason=reason, actor_user_id=actor,
                       detail={**detail, "direction": "out"})
        await audit.record(session, action_code="incident.split", actor_user_id=actor,
                           detail={"incident": incident.reference, "reason": reason, **detail})
        await repo.refresh_incident_summary(session, incident)
        # Spec 07: both the original and any new incident changed membership.
        await enqueue_incident_intelligence(session, incident)
        if new_incident is not None:
            await enqueue_incident_intelligence(session, new_incident)
    except IntegrityError:
        await session.rollback()
        raise ConflictError("A concurrent change conflicted with this split. Reload and try again.") from None
    except Exception:
        await session.rollback()
        raise
    await _commit_or_conflict(session)
    return incident, new_incident, removed


async def reprocess(session: AsyncSession, scope: StaffScope, reference: str, reason: str) -> ReprocessResult:
    complaint = await session.scalar(select(Complaint).where(Complaint.reference == _normalize_ref(reference)))
    if complaint is None:
        raise NotFoundError("Complaint not found.")
    if not scope.is_admin:
        domains = {d.get("domain") for d in (complaint.preliminary_categories or []) if isinstance(d, dict)}
        membership = await repo.active_membership(session, complaint.id)
        if membership is not None:
            inc = await session.get(Incident, membership.incident_id)
            domains |= set(inc.domains or []) if inc else set()
        if not scope.sees(d for d in domains if isinstance(d, str)):
            raise NotFoundError("Complaint not found.")
    _require_supervisor(scope)
    # reprocess_complaint locks the complaint row, writes the audit entry and commits.
    return await reprocess_complaint(session, complaint.id, scope.user, reason)


async def incident_reference_for_complaint(session: AsyncSession, complaint_id: uuid.UUID) -> str | None:
    """The only incident information a citizen or guest sees about their own report."""
    return await repo.open_incident_reference_for_complaint(session, complaint_id)
