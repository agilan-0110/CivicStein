"""Correlation engine: candidate search, scoring, conservative grouping (Spec 05).

`correlate_complaint` runs once per finalized complaint inside a durable job:

1. Lock the complaint row (PostgreSQL `FOR UPDATE`) so two runs for the same
   complaint serialize.
2. Search analysed complaints inside the time window: spatial neighbours within
   the radius plus a GPS-accuracy allowance (PostGIS `ST_DWithin`), plus the
   nearest text neighbours (pgvector `<=>`). SQLite, used by isolated tests,
   applies a bounding box, haversine and in-Python cosine with the same meaning.
3. Score each pair with the pure functions in `scoring` and persist pairs at or
   above the record threshold as `CorrelationCandidate` rows, idempotently.
4. Group conservatively, best candidate first:
   - eligible pairs become `proposed` for human review;
   - a pair is auto-approved only when `is_auto_eligible` holds (same domain that
     is each complaint's confident, unambiguous top AI category; spatial, semantic
     and temporal each present and strong; no uncertain category; new complaint
     not yet grouped). Failed criteria are stored in `_meta.auto_blockers`;
   - joining an existing incident requires eligibility against at least half of
     its active members (chaining guard); otherwise the pair is `not_eligible`;
   - two existing incidents are never merged automatically.

Missing signals stay missing; nothing is fabricated. Scores are heuristics, and
grouping never establishes a root cause or authorizes a repair.
"""

from __future__ import annotations

import json
import logging
import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Sequence

from sqlalchemy import Text, and_, cast, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import as_utc, utcnow
from app.intelligence.correlation.scoring import (
    ENGINE_VERSION,
    HEURISTIC_NOTE,
    ComplaintSignals,
    ScoreBreakdown,
    ScoringConfig,
    ai_category_confidences,
    auto_blockers,
    build_categories,
    cosine,
    haversine_m,
    is_auto_eligible,
    is_proposal_eligible,
    is_recordable,
    meets_incident_quorum,
    score_pair,
)
from app.intelligence.models import AIAnalysis, ComplaintEmbedding
from app.modules.audit import service as audit
from app.modules.complaints.models import Complaint
from app.modules.incidents import repository as repo
from app.modules.incidents.models import CorrelationCandidate, Incident, IncidentComplaint
from app.workers.queue import enqueue_incident_intelligence

logger = logging.getLogger(__name__)

# Complaints still in these statuses have no finished analysis and are skipped;
# they correlate against this one when their own job runs.
NOT_ANALYSED: tuple[str, ...] = ("submitted", "processing")
SPATIAL_LIMIT = 50
SEMANTIC_LIMIT = 10
SQLITE_SCAN_LIMIT = 500
HISTORY_DAYS = 365
# ST_DWithin on geography is spheroidal; scoring uses a sphere. A small search
# margin keeps boundary pairs; scoring alone decides whether they are in range.
SEARCH_MARGIN = 1.01
METRES_PER_DEGREE_LAT = 111_320.0

AUTO_REASON = (
    "Automatic same-category grouping by the correlation engine. Grouping does not "
    "establish a root cause or authorize a repair."
)
CREATED_REASON = "Incident created by the correlation engine for an automatic same-category grouping."


class CorrelationConflictError(RuntimeError):
    """A concurrent change violated a uniqueness rule. The transaction was rolled
    back; rerunning the job sees the committed state and is safe."""

    retryable = True


# PostgreSQL deadlock_detected and serialization_failure. Two related complaints
# correlated at the same moment lock each other's rows through the candidate and
# membership foreign keys; PostgreSQL aborts one run (seen on live PostgreSQL,
# Spec 05 task 7.5). Like a uniqueness conflict, a rerun sees the committed state.
_RETRYABLE_SQLSTATES = frozenset({"40P01", "40001"})


def _is_retryable_conflict(exc: DBAPIError) -> bool:
    if isinstance(exc, IntegrityError):
        return True
    orig = getattr(exc, "orig", None)
    return (getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)) in _RETRYABLE_SQLSTATES


@dataclass
class CorrelationResult:
    complaint_id: uuid.UUID
    status: str  # "correlated", "not_ready", "not_found"
    considered: int = 0
    recorded: int = 0
    proposed: int = 0
    not_eligible: int = 0
    auto_grouped: int = 0
    incident_id: uuid.UUID | None = None
    incident_reference: str | None = None
    created_incident: bool = False
    candidate_ids: list[uuid.UUID] = field(default_factory=list)


@dataclass
class _Loaded:
    complaint: Complaint
    signals: ComplaintSignals
    leading_domain: str | None


# ------------------------------------------------------------------ #
# Public entry point
# ------------------------------------------------------------------ #


async def correlate_complaint(
    session: AsyncSession,
    complaint_id: uuid.UUID,
    *,
    config: ScoringConfig | None = None,
    commit: bool = True,
) -> CorrelationResult:
    """Correlate one finalized complaint. Idempotent per engine version."""
    cfg = config or ScoringConfig.from_settings()
    try:
        result = await _correlate(session, complaint_id, cfg)
        if commit:
            await session.commit()
        return result
    except DBAPIError as exc:
        if not _is_retryable_conflict(exc):
            raise
        await session.rollback()
        logger.info("Correlation conflict; job will retry", extra={"complaint_id": str(complaint_id)})
        raise CorrelationConflictError("Concurrent correlation change; retry.") from exc


async def _correlate(session: AsyncSession, complaint_id: uuid.UUID, cfg: ScoringConfig) -> CorrelationResult:
    complaint = await session.scalar(
        select(Complaint).where(Complaint.id == complaint_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if complaint is None:
        return CorrelationResult(complaint_id=complaint_id, status="not_found")
    if complaint.status in NOT_ANALYSED:
        return CorrelationResult(complaint_id=complaint_id, status="not_ready")

    result = CorrelationResult(complaint_id=complaint_id, status="correlated")
    related_ids = await search_candidates(session, complaint, cfg)
    related = await _complaints(session, related_ids)
    loaded = await load_signals(session, [complaint, *related])
    new = loaded[complaint.id]
    history = await _nearby_incidents(session, complaint, cfg)

    existing = {
        c.related_complaint_id: c
        for c in await session.scalars(
            select(CorrelationCandidate).where(
                CorrelationCandidate.complaint_id == complaint.id,
                CorrelationCandidate.engine_version == ENGINE_VERSION,
            )
        )
    }
    # Pairs already scored from the other side keep a single candidate row.
    reverse = set(
        await session.scalars(
            select(CorrelationCandidate.complaint_id).where(
                CorrelationCandidate.related_complaint_id == complaint.id,
                CorrelationCandidate.engine_version == ENGINE_VERSION,
            )
        )
    )
    memberships = await repo.active_memberships(session, [complaint.id, *related_ids])

    scored: list[tuple[CorrelationCandidate, ScoreBreakdown, _Loaded]] = []
    for other in related:
        if other.id in reverse:
            continue
        result.considered += 1
        item = loaded[other.id]
        breakdown = _score(new, item, history, memberships, cfg)
        candidate = existing.get(other.id)
        if candidate is None:
            if not is_recordable(breakdown, cfg):
                continue
            candidate = await _insert_candidate(
                session, complaint.id, other.id, breakdown, cfg,
                new_has_membership=complaint.id in memberships,
            )
        scored.append((candidate, breakdown, item))

    scored.sort(key=lambda t: (-t[1].total, str(t[2].complaint.id)))
    member_cache: dict[uuid.UUID, _Loaded] = dict(loaded)
    for candidate, breakdown, item in scored:
        if candidate.status != "proposed":
            continue  # not eligible, or already decided in an earlier run
        await _group(session, result, loaded[complaint.id], candidate, breakdown, item,
                     memberships, history, member_cache, cfg)

    for candidate, _, _ in scored:
        result.candidate_ids.append(candidate.id)
        result.recorded += 1
        if candidate.status == "proposed":
            result.proposed += 1
        elif candidate.status == "not_eligible":
            result.not_eligible += 1
    await session.flush()
    return result


# ------------------------------------------------------------------ #
# Grouping
# ------------------------------------------------------------------ #


async def _group(
    session: AsyncSession,
    result: CorrelationResult,
    new: _Loaded,
    candidate: CorrelationCandidate,
    breakdown: ScoreBreakdown,
    other: _Loaded,
    memberships: dict[uuid.UUID, IncidentComplaint],
    history: list[Incident],
    cache: dict[uuid.UUID, _Loaded],
    cfg: ScoringConfig,
) -> None:
    new_id, other_id = new.complaint.id, other.complaint.id
    m_new, m_other = memberships.get(new_id), memberships.get(other_id)
    if m_new is not None:
        # The new complaint is already grouped. Joining another incident would be
        # a merge, which is never automatic; the proposal stays for staff review.
        return

    target_id = m_other.incident_id if m_other else None
    if target_id is not None and not repo.is_open(await session.get(Incident, target_id)):
        return  # never join a merged incident; the proposal stays for staff review
    if target_id is not None:
        guard = await _chaining_guard(session, new, target_id, memberships, history, cache, cfg)
        _set_meta(candidate, chaining_guard=guard)
        if not guard["passed"]:
            candidate.status = "not_eligible"
            candidate.eligible = False
            candidate.auto_eligible = False
            return

    if not is_auto_eligible(breakdown, cfg, new_has_active_membership=False):
        return  # stays "proposed" for human approval

    domains = list(dict.fromkeys(breakdown.best_domains or ()))
    created = False
    if target_id is None:
        incident = await repo.create_incident(session, domains=domains)
        await repo.add_membership(
            session, incident_id=incident.id, complaint_id=other_id, source="seed",
            reason="First report of an automatically grouped incident.",
        )
        repo.add_event(
            session, incident_id=incident.id, event_type="created", reason=CREATED_REASON,
            candidate_id=candidate.id,
            detail={"seed_complaint": other.complaint.reference, "domains": domains,
                    "engine_version": ENGINE_VERSION},
        )
        created = True
    else:
        incident = await repo.lock_incident(session, target_id)
        current = await repo.active_membership(session, other_id)
        if not repo.is_open(incident) or current is None \
                or current.incident_id != target_id:
            return  # state changed underneath us; leave the proposal for review

    membership = await repo.add_membership(
        session, incident_id=incident.id, complaint_id=new_id, source="auto", reason=AUTO_REASON[:500],
    )
    if created:
        memberships[other_id] = await repo.active_membership(session, other_id)  # type: ignore[assignment]
    memberships[new_id] = membership

    candidate.status = "auto_approved"
    candidate.decided_at = utcnow()
    candidate.decided_by_user_id = None
    candidate.decision_reason = AUTO_REASON[:500]
    detail = {
        "complaint": new.complaint.reference,
        "related_complaint": other.complaint.reference,
        "candidate_id": str(candidate.id),
        "total_score": round(breakdown.total, 4),
        "domains": domains,
        "engine_version": ENGINE_VERSION,
        "rules_version": breakdown.rules_version,
        "created_incident": created,
    }
    repo.add_event(session, incident_id=incident.id, event_type="auto_grouped", reason=AUTO_REASON,
                   candidate_id=candidate.id, detail=detail)
    await audit.record(session, action_code="incident.auto_grouped", actor_user_id=None,
                       detail={"incident": incident.reference, **detail})
    await repo.refresh_incident_summary(
        session, incident,
        member_domains={new_id: new.leading_domain, other_id: other.leading_domain},
        extra_domains=domains,
    )
    # Spec 07: membership changed, so queue incident intelligence in this transaction.
    await enqueue_incident_intelligence(session, incident)
    result.auto_grouped += 1
    result.incident_id = incident.id
    result.incident_reference = incident.reference
    result.created_incident = result.created_incident or created


async def _chaining_guard(
    session: AsyncSession,
    new: _Loaded,
    incident_id: uuid.UUID,
    memberships: dict[uuid.UUID, IncidentComplaint],
    history: list[Incident],
    cache: dict[uuid.UUID, _Loaded],
    cfg: ScoringConfig,
) -> dict[str, Any]:
    """Count active members the new complaint is proposal-eligible against."""
    member_ids = [m for m in await repo.active_member_ids(session, incident_id) if m != new.complaint.id]
    missing = [m for m in member_ids if m not in cache]
    if missing:
        cache.update(await load_signals(session, await _complaints(session, missing)))
    member_memberships = await repo.active_memberships(session, member_ids)
    eligible = 0
    for member_id in member_ids:
        item = cache.get(member_id)
        if item is None:
            continue
        b = _score(new, item, history, {**member_memberships, **memberships}, cfg)
        if is_proposal_eligible(b, cfg):
            eligible += 1
    return {
        "incident_id": str(incident_id),
        "active_members": len(member_ids),
        "eligible_members": eligible,
        "passed": meets_incident_quorum(eligible, len(member_ids)),
    }


# ------------------------------------------------------------------ #
# Scoring and persistence
# ------------------------------------------------------------------ #


def _score(
    new: _Loaded,
    other: _Loaded,
    history: list[Incident],
    memberships: dict[uuid.UUID, IncidentComplaint],
    cfg: ScoringConfig,
) -> ScoreBreakdown:
    first = score_pair(new.signals, other.signals, config=cfg)
    if not first.best_domains or not history:
        return first
    exclude = {m.incident_id for cid, m in memberships.items() if cid in (new.complaint.id, other.complaint.id)}
    wanted = set(first.best_domains)
    prior = sum(1 for inc in history if inc.id not in exclude and wanted <= set(inc.domains or []))
    if prior <= 0:
        return first
    return score_pair(new.signals, other.signals, prior_incidents=prior, config=cfg)


def components_json(b: ScoreBreakdown, **meta: Any) -> dict[str, Any]:
    """Serialize a breakdown for `correlation_candidates.components`.

    One key per component plus `_meta` with grouping context (best domains,
    radius/window flags, uncertainty, chaining guard result).
    """
    out: dict[str, Any] = {
        name: {"score": c.value, "weight": c.weight, "missing": c.missing,
               "explanation": c.explanation, "evidence": c.evidence}
        for name, c in b.components.items()
    }
    out["_meta"] = {
        "engine_version": b.engine_version,
        "rules_version": b.rules_version,
        "total": b.total,
        "within_radius": b.within_radius,
        "within_window": b.within_window,
        "best_domains": list(b.best_domains) if b.best_domains else None,
        "cross_category": b.cross_category,
        "uncertain": b.uncertain,
        "category_new": b.category_new.model_dump(),
        "category_related": b.category_related.model_dump(),
        "note": HEURISTIC_NOTE,
        **meta,
    }
    return out


def _set_meta(candidate: CorrelationCandidate, **values: Any) -> None:
    components = dict(candidate.components or {})
    meta = dict(components.get("_meta") or {})
    meta.update(values)
    components["_meta"] = meta
    candidate.components = components  # reassign so the JSON change is persisted


async def _insert_candidate(
    session: AsyncSession,
    complaint_id: uuid.UUID,
    related_id: uuid.UUID,
    b: ScoreBreakdown,
    cfg: ScoringConfig,
    *,
    new_has_membership: bool,
) -> CorrelationCandidate:
    eligible = is_proposal_eligible(b, cfg)
    blockers = auto_blockers(b, cfg, new_has_active_membership=new_has_membership)
    candidate = CorrelationCandidate(
        complaint_id=complaint_id,
        related_complaint_id=related_id,
        engine_version=ENGINE_VERSION,
        rules_version=b.rules_version,
        total_score=b.total,
        components=components_json(b, auto_blockers=blockers),
        missing=list(b.missing),
        eligible=eligible,
        auto_eligible=not blockers,
        cross_category=b.cross_category,
        distance_m=b.distance_m,
        status="proposed" if eligible else "not_eligible",
    )
    try:
        async with session.begin_nested():
            session.add(candidate)
            await session.flush()
    except IntegrityError:
        # A concurrent run inserted the same (pair, engine version); reuse it.
        found = await session.scalar(
            select(CorrelationCandidate).where(
                CorrelationCandidate.complaint_id == complaint_id,
                CorrelationCandidate.related_complaint_id == related_id,
                CorrelationCandidate.engine_version == ENGINE_VERSION,
            )
        )
        if found is None:
            raise
        return found
    return candidate


# ------------------------------------------------------------------ #
# Signals
# ------------------------------------------------------------------ #


def _parse_vector(raw: Any, dims: int) -> list[float] | None:
    try:
        values = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return None
    if not isinstance(values, list) or len(values) != dims or not values:
        return None
    out: list[float] = []
    for v in values:
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
            return None
        out.append(float(v))
    return out


def _current_embedding_join() -> Any:
    """Join condition: an embedding row counts only at its complaint's current analysis version."""
    return and_(
        Complaint.id == ComplaintEmbedding.complaint_id,
        Complaint.analysis_version == ComplaintEmbedding.analysis_version,
    )


async def load_signals(session: AsyncSession, complaints: Sequence[Complaint]) -> dict[uuid.UUID, _Loaded]:
    """Build scoring signals from stored data only (never fabricated)."""
    by_id = {c.id: c for c in complaints}
    if not by_id:
        return {}
    ids = list(by_id)
    latest: dict[tuple[uuid.UUID, str], AIAnalysis] = {}
    for a in await session.scalars(
        select(AIAnalysis).where(
            AIAnalysis.complaint_id.in_(ids),
            AIAnalysis.status == "ok",
            AIAnalysis.kind.in_(("classification", "vision", "transcription")),
        )
    ):
        if a.version > (by_id[a.complaint_id].analysis_version or 1):
            continue
        key = (a.complaint_id, a.kind)
        if key not in latest or a.version > latest[key].version:
            latest[key] = a

    # Only the embedding of each complaint's current analysis version counts;
    # a stale-version row is a missing semantic signal (Requirements 1.2, 1.6).
    vectors: dict[uuid.UUID, list[float]] = {}
    rows = await session.execute(
        select(
            ComplaintEmbedding.complaint_id,
            ComplaintEmbedding.dims,
            cast(ComplaintEmbedding.embedding, Text),
        )
        .join(Complaint, _current_embedding_join())
        .where(ComplaintEmbedding.complaint_id.in_(ids))
    )
    for cid, dims, raw in rows:
        vec = _parse_vector(raw, dims)
        if vec is not None:
            vectors[cid] = vec

    out: dict[uuid.UUID, _Loaded] = {}
    for cid, c in by_id.items():
        classification = latest.get((cid, "classification"))
        vision = latest.get((cid, "vision"))
        transcript = latest.get((cid, "transcription"))
        if classification is not None:
            ai = classification.result.get("candidates") or []
            uncertain = bool(classification.result.get("uncertain", True))
            ai_only = ai_category_confidences(ai if isinstance(ai, list) else [])
        else:
            ai = (vision.result.get("candidate_domains") if vision else None) or []
            uncertain = True  # no classification step: never treat categories as certain
            ai_only = {}  # no classification: the auto-grouping category gate cannot pass
        texts = [c.description or ""]
        if transcript is not None:
            texts += [transcript.result.get("original_text") or "", transcript.result.get("english_text") or ""]
        categories = build_categories(ai if isinstance(ai, list) else [], "\n".join(t for t in texts if t))
        signals = ComplaintSignals(
            created_at=as_utc(c.received_at),
            latitude=c.latitude,
            longitude=c.longitude,
            accuracy_m=c.gps_accuracy_m,
            categories=categories,
            uncertain=uncertain or not categories,
            embedding=vectors.get(cid),
            ai_categories=ai_only,
        )
        leading = max(sorted(categories), key=lambda d: categories[d]) if categories else None
        out[cid] = _Loaded(complaint=c, signals=signals, leading_domain=leading)
    return out


async def _complaints(session: AsyncSession, ids: Iterable[uuid.UUID]) -> list[Complaint]:
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        return []
    rows = {c.id: c for c in await session.scalars(select(Complaint).where(Complaint.id.in_(wanted)))}
    return [rows[i] for i in wanted if i in rows]


# ------------------------------------------------------------------ #
# Candidate search
# ------------------------------------------------------------------ #

_SCHEMA_CACHE: dict[str, str] = {}


def _dialect(session: AsyncSession) -> str:
    return session.get_bind().dialect.name


def _db_time(session: AsyncSession, value: datetime) -> datetime:
    value = as_utc(value)  # type: ignore[assignment]
    if _dialect(session) == "sqlite":
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _window(session: AsyncSession, complaint: Complaint, cfg: ScoringConfig) -> tuple[datetime, datetime]:
    t = as_utc(complaint.received_at) or utcnow()
    w = timedelta(hours=cfg.window_hours)
    return _db_time(session, t - w), _db_time(session, t + w)


def _search_distance(cfg: ScoringConfig, acc_new: float | None, acc_other: float | None) -> float:
    slack = min(max(0.0, acc_new or 0.0) + max(0.0, acc_other or 0.0), cfg.radius_m / 2)
    return (cfg.radius_m + slack) * SEARCH_MARGIN


async def _extension_schema(session: AsyncSession, name: str) -> str:
    """Quoted schema of an installed extension (Supabase uses `extensions`)."""
    if name not in _SCHEMA_CACHE:
        schema = await session.scalar(
            text(
                "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace "
                "WHERE e.extname = :name"
            ),
            {"name": name},
        )
        if schema is None:
            raise RuntimeError(f"PostgreSQL extension {name!r} is not installed.")
        _SCHEMA_CACHE[name] = '"' + str(schema).replace('"', '""') + '"'
    return _SCHEMA_CACHE[name]


_NOT_ANALYSED_SQL = "(" + ", ".join(f"'{s}'" for s in NOT_ANALYSED) + ")"


async def search_candidates(session: AsyncSession, complaint: Complaint, cfg: ScoringConfig) -> list[uuid.UUID]:
    """Spatial neighbours (bounded) followed by nearest text neighbours (bounded)."""
    if _dialect(session) == "postgresql":
        spatial = await _pg_spatial(session, complaint, cfg)
        semantic = await _pg_semantic(session, complaint, cfg)
    else:
        spatial = await _sqlite_spatial(session, complaint, cfg)
        semantic = await _sqlite_semantic(session, complaint, cfg)
    return list(dict.fromkeys([*spatial, *semantic]))


async def _pg_spatial(session: AsyncSession, complaint: Complaint, cfg: ScoringConfig) -> list[uuid.UUID]:
    if complaint.latitude is None or complaint.longitude is None:
        return []
    pg = await _extension_schema(session, "postgis")
    lo, hi = _window(session, complaint, cfg)
    sql = text(
        f"""
        SELECT c.id FROM complaints c JOIN complaints n ON n.id = :cid
        WHERE c.id <> n.id
          AND c.location IS NOT NULL AND n.location IS NOT NULL
          AND c.status NOT IN {_NOT_ANALYSED_SQL}
          AND c.received_at BETWEEN :lo AND :hi
          AND {pg}.st_dwithin(
                c.location, n.location,
                (CAST(:radius AS double precision)
                 + LEAST(GREATEST(COALESCE(n.gps_accuracy_m, 0), 0) + GREATEST(COALESCE(c.gps_accuracy_m, 0), 0),
                         CAST(:half AS double precision))) * CAST(:margin AS double precision))
        ORDER BY {pg}.st_distance(c.location, n.location), c.id
        LIMIT :lim
        """
    )
    rows = await session.scalars(sql, {
        "cid": complaint.id, "lo": lo, "hi": hi, "radius": cfg.radius_m, "half": cfg.radius_m / 2,
        "margin": SEARCH_MARGIN, "lim": SPATIAL_LIMIT,
    })
    return [uuid.UUID(str(r)) for r in rows]


async def _pg_semantic(session: AsyncSession, complaint: Complaint, cfg: ScoringConfig) -> list[uuid.UUID]:
    vec = await _extension_schema(session, "vector")
    lo, hi = _window(session, complaint, cfg)
    sql = text(
        f"""
        SELECT e.complaint_id FROM complaint_embeddings e
        JOIN complaints c ON c.id = e.complaint_id AND e.analysis_version = c.analysis_version
        JOIN complaints nc ON nc.id = :cid
        JOIN complaint_embeddings ne ON ne.complaint_id = nc.id AND ne.analysis_version = nc.analysis_version
        WHERE e.complaint_id <> :cid
          AND c.status NOT IN {_NOT_ANALYSED_SQL}
          AND c.received_at BETWEEN :lo AND :hi
        ORDER BY e.embedding OPERATOR({vec}.<=>) ne.embedding, e.complaint_id
        LIMIT :lim
        """
    )
    rows = await session.scalars(sql, {"cid": complaint.id, "lo": lo, "hi": hi, "lim": SEMANTIC_LIMIT})
    return [uuid.UUID(str(r)) for r in rows]


def _bbox(lat: float, lon: float, metres: float) -> tuple[float, float, float, float]:
    dlat = metres / METRES_PER_DEGREE_LAT
    dlon = metres / (METRES_PER_DEGREE_LAT * max(math.cos(math.radians(lat)), 1e-6))
    return lat - dlat, lat + dlat, lon - dlon, lon + dlon


async def _sqlite_spatial(session: AsyncSession, complaint: Complaint, cfg: ScoringConfig) -> list[uuid.UUID]:
    lat, lon = complaint.latitude, complaint.longitude
    if lat is None or lon is None:
        return []
    lo, hi = _window(session, complaint, cfg)
    widest = _search_distance(cfg, complaint.gps_accuracy_m, cfg.radius_m)
    lat0, lat1, lon0, lon1 = _bbox(lat, lon, widest)
    rows = (await session.execute(
        select(Complaint.id, Complaint.latitude, Complaint.longitude, Complaint.gps_accuracy_m).where(
            Complaint.id != complaint.id,
            Complaint.status.not_in(NOT_ANALYSED),
            Complaint.received_at.between(lo, hi),
            Complaint.latitude.between(lat0, lat1),
            Complaint.longitude.between(lon0, lon1),
        ).limit(SQLITE_SCAN_LIMIT)
    )).all()
    hits: list[tuple[float, str, uuid.UUID]] = []
    for cid, olat, olon, oacc in rows:
        d = haversine_m(lat, lon, olat, olon)
        if d <= _search_distance(cfg, complaint.gps_accuracy_m, oacc):
            hits.append((d, str(cid), cid))
    hits.sort()
    return [cid for _, _, cid in hits[:SPATIAL_LIMIT]]


async def _sqlite_semantic(session: AsyncSession, complaint: Complaint, cfg: ScoringConfig) -> list[uuid.UUID]:
    own = (await session.execute(
        select(ComplaintEmbedding.dims, cast(ComplaintEmbedding.embedding, Text))
        .join(Complaint, _current_embedding_join())
        .where(ComplaintEmbedding.complaint_id == complaint.id)
    )).first()
    vec = _parse_vector(own[1], own[0]) if own else None
    if vec is None:
        return []
    lo, hi = _window(session, complaint, cfg)
    rows = (await session.execute(
        select(ComplaintEmbedding.complaint_id, ComplaintEmbedding.dims, cast(ComplaintEmbedding.embedding, Text))
        .join(Complaint, _current_embedding_join())
        .where(
            ComplaintEmbedding.complaint_id != complaint.id,
            Complaint.status.not_in(NOT_ANALYSED),
            Complaint.received_at.between(lo, hi),
        ).limit(SQLITE_SCAN_LIMIT)
    )).all()
    ranked: list[tuple[float, str, uuid.UUID]] = []
    for cid, dims, raw in rows:
        other = _parse_vector(raw, dims)
        cos = cosine(vec, other) if other else None
        if cos is not None:
            ranked.append((-cos, str(cid), cid))
    ranked.sort()
    return [cid for _, _, cid in ranked[:SEMANTIC_LIMIT]]


async def _nearby_incidents(session: AsyncSession, complaint: Complaint, cfg: ScoringConfig) -> list[Incident]:
    """Unmerged incidents within 2R created in the 365 days before the complaint."""
    lat, lon = complaint.latitude, complaint.longitude
    if lat is None or lon is None:
        return []
    t = as_utc(complaint.received_at) or utcnow()
    lat0, lat1, lon0, lon1 = _bbox(lat, lon, 2 * cfg.radius_m)
    rows = await session.scalars(
        select(Incident).where(
            repo.incident_is_open(),
            Incident.created_at.between(_db_time(session, t - timedelta(days=HISTORY_DAYS)), _db_time(session, t)),
            Incident.centroid_latitude.between(lat0, lat1),
            Incident.centroid_longitude.between(lon0, lon1),
        ).limit(SQLITE_SCAN_LIMIT)
    )
    return [
        inc for inc in rows
        if haversine_m(lat, lon, inc.centroid_latitude, inc.centroid_longitude) <= 2 * cfg.radius_m  # type: ignore[arg-type]
    ]
