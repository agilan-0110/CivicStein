"""Property-based tests (Hypothesis) for correlation scoring and grouping (Spec 05, task 2.3).

Each test names the design property it validates. All complaints are synthetic.
Scoring properties run on the pure functions; the single-membership property runs
the real engine on a fresh in-memory SQLite database per example.
"""

from __future__ import annotations

import asyncio
import itertools
import math
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.intelligence.correlation.rules import DOMAINS
from app.intelligence.correlation.scoring import (
    COMPONENTS,
    CORE_COMPONENTS,
    ComplaintSignals,
    ScoringConfig,
    is_auto_eligible,
    is_proposal_eligible,
    score_pair,
)

pytestmark = pytest.mark.usefixtures("patched_env")

CFG = ScoringConfig()
FAST = settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
DB = settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])

BASE_LAT, BASE_LON = 13.0827, 80.2707  # synthetic point in Chennai
T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
M_PER_DEG_LAT = 111_320.0


def _offset(north_m: float, east_m: float) -> tuple[float, float]:
    lat = BASE_LAT + north_m / M_PER_DEG_LAT
    lon = BASE_LON + east_m / (M_PER_DEG_LAT * math.cos(math.radians(BASE_LAT)))
    return lat, lon


# ------------------------------------------------------------------ #
# Strategies
# ------------------------------------------------------------------ #

unit = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)
domain = st.sampled_from(DOMAINS)
categories = st.dictionaries(domain, unit, max_size=3)
embedding = st.lists(st.floats(min_value=-1.0, max_value=1.0, allow_nan=False), min_size=4, max_size=4)

local_coords = st.tuples(
    st.floats(min_value=-400, max_value=400, allow_nan=False),
    st.floats(min_value=-400, max_value=400, allow_nan=False),
).map(lambda ne: _offset(*ne))
global_coords = st.tuples(
    st.floats(min_value=-90, max_value=90, allow_nan=False),
    st.floats(min_value=-180, max_value=180, allow_nan=False),
)
invalid_coords = st.sampled_from([(float("nan"), BASE_LON), (95.0, BASE_LON), (BASE_LAT, 200.0), (None, BASE_LON)])
coords = st.one_of(local_coords, local_coords, global_coords, invalid_coords, st.just((None, None)))
created = st.one_of(
    st.none(),
    st.floats(min_value=-1000, max_value=1000, allow_nan=False).map(lambda h: T0 + timedelta(hours=h)),
)
accuracy = st.one_of(st.none(), st.floats(min_value=-10, max_value=500, allow_nan=False))


@st.composite
def signals(draw) -> ComplaintSignals:
    lat, lon = draw(coords)
    return ComplaintSignals(
        created_at=draw(created),
        latitude=lat,
        longitude=lon,
        accuracy_m=draw(accuracy),
        categories=draw(categories),
        uncertain=draw(st.booleans()),
        embedding=draw(st.one_of(st.none(), embedding)),
        ai_categories=draw(categories),
    )


@st.composite
def strong_pair(draw) -> tuple[ComplaintSignals, ComplaintSignals]:
    """Close in space and time, same or related domains, similar text, AI-classified."""
    da, db = draw(domain), draw(domain)
    vec = draw(embedding.filter(lambda v: any(abs(x) > 0.1 for x in v)))
    ca, cb = {da: draw(st.floats(0.8, 1.0))}, {db: draw(st.floats(0.8, 1.0))}
    a = ComplaintSignals(
        created_at=T0, latitude=BASE_LAT, longitude=BASE_LON, accuracy_m=draw(st.floats(0, 20)),
        categories=ca, uncertain=False, embedding=vec, ai_categories=dict(ca),
    )
    lat, lon = _offset(draw(st.floats(-20, 20)), draw(st.floats(-20, 20)))
    b = ComplaintSignals(
        created_at=T0 + timedelta(hours=draw(st.floats(0, 24))), latitude=lat, longitude=lon,
        accuracy_m=draw(st.floats(0, 20)), categories=cb, uncertain=False,
        embedding=list(vec), ai_categories=dict(cb),
    )
    return a, b


priors = st.one_of(st.none(), st.integers(min_value=-2, max_value=10))


def _replace(s: ComplaintSignals, **kw) -> ComplaintSignals:
    fields = dict(created_at=s.created_at, latitude=s.latitude, longitude=s.longitude, accuracy_m=s.accuracy_m,
                  categories=s.categories, uncertain=s.uncertain, embedding=s.embedding,
                  ai_categories=s.ai_categories)
    fields.update(kw)
    return ComplaintSignals(**fields)


# ------------------------------------------------------------------ #
# Property 1: Score bounds
# ------------------------------------------------------------------ #


# Feature: complaint-correlation, Property 1: Score bounds
# **Validates: Requirements 2.2, 2.3**
@FAST
@given(signals(), signals(), priors)
def test_property_score_bounds(a, b, prior):
    br = score_pair(a, b, prior_incidents=prior, config=CFG)

    assert 0.0 <= br.total <= 1.0
    for name in COMPONENTS:
        comp = br.components[name]
        assert comp.missing == (comp.value is None)
        assert comp.value is None or 0.0 <= comp.value <= 1.0
    assert br.missing == [n for n in COMPONENTS if br.components[n].missing]

    # Missing core signals count as 0 but keep their weight; missing history is dropped.
    num = sum(CFG.weight(n) * (br.value(n) or 0.0) for n in COMPONENTS)
    den = sum(CFG.weight(n) for n in CORE_COMPONENTS)
    if not br.components["history"].missing:
        den += CFG.w_history
    assert br.total == pytest.approx(num / den, abs=1e-9)


# Feature: complaint-correlation, Property 1: Score bounds (missing signals never raise the total)
# **Validates: Requirements 2.2, 2.3**
@FAST
@given(
    st.one_of(signals(), strong_pair().map(lambda p: p[0])),
    st.one_of(signals(), strong_pair().map(lambda p: p[1])),
    priors,
    st.sets(st.sampled_from(["coords", "categories", "embedding", "created_at"]), min_size=1),
)
def test_property_missing_core_signal_never_raises_total(a, b, prior, removed):
    full = score_pair(a, b, prior_incidents=prior, config=CFG)
    kw: dict = {}
    if "coords" in removed:
        kw.update(latitude=None, longitude=None)
    if "categories" in removed:
        kw["categories"] = {}
    if "embedding" in removed:
        kw["embedding"] = None
    if "created_at" in removed:
        kw["created_at"] = None
    reduced = score_pair(_replace(a, **kw), b, prior_incidents=prior, config=CFG)

    assert reduced.total <= full.total + 1e-12
    for name in ("spatial" if "coords" in removed else None, "dependency" if "categories" in removed else None,
                 "semantic" if "embedding" in removed else None, "temporal" if "created_at" in removed else None):
        if name:
            assert name in reduced.missing


# ------------------------------------------------------------------ #
# Property 2: No proximity-only or text-only grouping
# ------------------------------------------------------------------ #

DEFECTS = ("no_categories", "no_rule", "low_confidence", "far", "no_coords", "outside_window")


def _apply_defect(a: ComplaintSignals, b: ComplaintSignals, defect: str, draw) -> tuple[ComplaintSignals, ComplaintSignals]:
    if defect == "no_categories":
        return a, _replace(b, categories={})
    if defect == "no_rule":
        # water_supply and streetlights have no dependency rule.
        return _replace(a, categories={"water_supply": 1.0}), _replace(b, categories={"streetlights": 1.0})
    if defect == "low_confidence":
        # Rule strength is at most 1.0 and dependency uses min(c_a/0.8, c_b/0.8),
        # so confidence <= 0.3 on one side keeps dependency <= 0.375 < 0.40.
        conf = draw(st.floats(min_value=0.0, max_value=0.3))
        return _replace(a, categories={k: conf for k in a.categories}), b
    if defect == "far":
        # Accuracy slack is capped at R/2, so anything beyond 1.5 R is out of range.
        lat, lon = _offset(0.0, draw(st.floats(min_value=1.5 * CFG.radius_m + 1, max_value=50_000)))
        return a, _replace(b, latitude=lat, longitude=lon)
    if defect == "no_coords":
        return a, _replace(b, latitude=None, longitude=None)
    if defect == "outside_window":
        hours = draw(st.floats(min_value=CFG.window_hours + 0.01, max_value=10_000))
        return a, _replace(b, created_at=T0 + timedelta(hours=hours))
    raise AssertionError(defect)


# Feature: complaint-correlation, Property 2: No proximity-only or text-only grouping
# **Validates: Requirements 3.1, 3.2**
@FAST
@given(strong_pair(), st.sampled_from(DEFECTS), priors, st.data())
def test_property_defective_pair_is_never_eligible(pair, defect, prior, data):
    a, b = _apply_defect(*pair, defect, data.draw)
    br = score_pair(a, b, prior_incidents=prior, config=CFG)

    assert not is_proposal_eligible(br, CFG), (defect, br.total, br.missing)
    assert not is_auto_eligible(br, CFG), (defect, br.total, br.missing)


# Feature: complaint-correlation, Property 2: No proximity-only or text-only grouping (arbitrary pairs)
# **Validates: Requirements 3.1, 3.2**
@FAST
@given(st.one_of(st.tuples(signals(), signals()), strong_pair()), priors)
def test_property_eligibility_requires_dependency_space_and_time(pair, prior):
    br = score_pair(*pair, prior_incidents=prior, config=CFG)
    dep, sp = br.value("dependency"), br.value("spatial")
    lacking = (
        dep is None or dep == 0 or dep < CFG.min_dependency
        or sp is None or sp == 0
        or not br.within_window
    )
    if lacking:
        assert not is_proposal_eligible(br, CFG)
        assert not is_auto_eligible(br, CFG)
    # Auto-grouping additionally needs text similarity; missing or weak text never auto-groups.
    se = br.value("semantic")
    if se is None or se < CFG.auto_min_semantic:
        assert not is_auto_eligible(br, CFG)


# ------------------------------------------------------------------ #
# Property 3: Cross-category never auto-approves
# ------------------------------------------------------------------ #

cross_pairs = st.tuples(domain, domain).filter(lambda p: p[0] != p[1])


# Feature: complaint-correlation, Property 3: Cross-category never auto-approves
# **Validates: Requirements 3.3, 3.4**
@FAST
@given(st.one_of(st.tuples(signals(), signals()), strong_pair()), cross_pairs, st.booleans(), priors)
def test_property_cross_category_never_auto_eligible(pair, cross, force_cross, prior):
    a, b = pair
    if force_cross:
        a, b = _replace(a, categories={cross[0]: 1.0}), _replace(b, categories={cross[1]: 1.0})
    br = score_pair(a, b, prior_incidents=prior, config=CFG)

    if br.best_domains is not None:
        assert br.cross_category == (br.best_domains[0] != br.best_domains[1])
    if br.cross_category or (br.best_domains and br.best_domains[0] != br.best_domains[1]):
        assert not is_auto_eligible(br, CFG)
        assert not is_auto_eligible(br, CFG, new_has_active_membership=False)
    if force_cross:
        assert br.best_domains is None or br.cross_category
        assert not is_auto_eligible(br, CFG)


# ------------------------------------------------------------------ #
# Property 5: Auto-approval requires strong independent evidence
# ------------------------------------------------------------------ #

ai_conf = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)


@st.composite
def gated_pair(draw) -> tuple[ComplaintSignals, ComplaintSignals]:
    """Same-domain-leaning pairs near the auto-approval gate.

    Each side gets 1-3 AI candidates (the shared domain may or may not be the
    top one), optional keyword-only extras, and evidence that is sometimes
    weakened or removed, so both outcomes of the gate are exercised.
    """
    shared = draw(domain)

    def side(created_at, north_m, east_m, vec):
        ai = {shared: draw(ai_conf)}
        for other in draw(st.lists(domain.filter(lambda d: d != shared), max_size=2, unique=True)):
            ai[other] = draw(ai_conf)
        keyword_only = draw(st.booleans())
        cats = {d: c for d, c in ai.items() if c >= 0.3}
        if keyword_only:
            ai = {}
            cats = {shared: 0.5}
        lat, lon = _offset(north_m, east_m)
        return ComplaintSignals(
            created_at=created_at, latitude=lat, longitude=lon, accuracy_m=draw(st.floats(0, 20)),
            categories=cats, uncertain=draw(st.booleans()) and draw(st.booleans()),
            embedding=vec, ai_categories=ai,
        )

    vec = draw(embedding.filter(lambda v: any(abs(x) > 0.1 for x in v)))
    other_vec = draw(st.one_of(st.just(list(vec)), st.just(list(vec)), st.none(), embedding))
    a = side(T0, 0.0, 0.0, vec)
    b = side(T0 + timedelta(hours=draw(st.floats(0, 300))), draw(st.floats(-80, 80)), draw(st.floats(-80, 80)),
             other_vec)
    return a, b


def _top_and_margin(ai: dict[str, float]) -> tuple[str | None, float, float]:
    if not ai:
        return None, 0.0, 0.0
    ranked = sorted(ai.items(), key=lambda t: (-t[1], t[0]))
    top_d, top_c = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    return top_d, top_c, top_c - second


# Feature: complaint-correlation, Property 5: Auto-approval requires strong independent evidence
# **Validates: Requirements 3.3, 3.8, 3.9, 3.10**
@FAST
@given(st.one_of(gated_pair(), gated_pair(), strong_pair(), st.tuples(signals(), signals())), priors, st.booleans())
def test_property_auto_eligible_implies_strong_independent_evidence(pair, prior, grouped):
    a, b = pair
    br = score_pair(a, b, prior_incidents=prior, config=CFG)
    if grouped:
        assert not is_auto_eligible(br, CFG, new_has_active_membership=True)
    if not is_auto_eligible(br, CFG):
        return
    sp, se, tp = br.value("spatial"), br.value("semantic"), br.value("temporal")
    assert sp is not None and sp >= CFG.auto_min_spatial
    assert se is not None and se >= CFG.auto_min_semantic
    assert tp is not None and tp >= CFG.auto_min_temporal
    assert br.total >= CFG.auto_threshold and not br.uncertain
    assert br.best_domains is not None and br.best_domains[0] == br.best_domains[1]
    shared = br.best_domains[0]
    for s in (a, b):
        top, conf, margin = _top_and_margin(dict(s.ai_categories))
        assert top == shared, "shared category must be each complaint's top AI category"
        assert conf >= CFG.auto_min_category_confidence - 1e-12
        assert margin >= CFG.auto_min_category_margin - 1e-12


# Feature: complaint-correlation, Property 5: Auto-approval requires strong independent evidence
# (a shared secondary category never auto-approves, whatever the total)
# **Validates: Requirements 3.3, 3.8, 3.9**
@FAST
@given(strong_pair(), cross_pairs, st.floats(0.3, 0.99), st.floats(0.7, 1.0), st.booleans(), priors)
def test_property_shared_secondary_category_never_auto_eligible(pair, doms, shared_conf, top_conf, swap, prior):
    a, b = pair
    top, shared = doms
    shared_conf = min(shared_conf, top_conf - 0.01)  # strictly secondary on one side
    secondary = {top: top_conf, shared: shared_conf}
    a = _replace(a, categories=secondary, ai_categories=secondary)
    b = _replace(b, categories={shared: 0.95}, ai_categories={shared: 0.95}, embedding=a.embedding)
    if swap:
        a, b = b, a
    br = score_pair(a, b, prior_incidents=prior, config=CFG)

    assert not is_auto_eligible(br, CFG)


# Feature: complaint-correlation, Property 5: Auto-approval requires strong independent evidence
# (missing semantic is proposal-only, and only with independent spatial, dependency and temporal)
# **Validates: Requirements 3.10**
@FAST
@given(st.one_of(gated_pair(), strong_pair(), st.tuples(signals(), signals())), priors)
def test_property_missing_semantic_is_never_auto_and_needs_independent_signals(pair, prior):
    a, b = pair
    br = score_pair(_replace(a, embedding=None), b, prior_incidents=prior, config=CFG)

    assert "semantic" in br.missing
    assert not is_auto_eligible(br, CFG)
    if is_proposal_eligible(br, CFG):
        sp, dep, tp = br.value("spatial"), br.value("dependency"), br.value("temporal")
        assert sp is not None and sp > 0 and br.within_radius
        assert dep is not None and dep >= CFG.min_dependency
        assert tp is not None and tp > 0 and br.within_window
        assert br.total >= CFG.proposal_threshold


# ------------------------------------------------------------------ #
# Property 4: Single active membership (engine on fresh SQLite)
# ------------------------------------------------------------------ #

DIMS = 384
DESCRIPTIONS = {
    "water_supply": "Water leaking from a burst pipe.",
    "roads": "Large pothole on the road.",
    "drainage": "Drain overflowing and waterlogging.",
}
_seq = itertools.count(1)

complaint_spec = st.fixed_dictionaries({
    "east_m": st.sampled_from([0.0, 5.0, 10.0, 20.0, 40.0, 90.0, 250.0]),
    "hours": st.floats(min_value=0, max_value=30),
    "domain": st.sampled_from(sorted(DESCRIPTIONS)),
    "vector": st.one_of(st.none(), st.integers(min_value=0, max_value=1)),
    "uncertain": st.booleans(),
})
operation = st.one_of(
    st.tuples(st.just("add"), complaint_spec),
    st.tuples(st.just("run"), st.integers(min_value=0, max_value=20)),
    st.tuples(st.just("manual"), st.integers(min_value=0, max_value=20)),
    st.tuples(st.just("remove"), st.integers(min_value=0, max_value=20)),
)


async def _fresh_db():
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    from app.core.database import Base
    from app.modules import registry  # noqa: F401  (registers every model)
    from app.modules.departments.models import DEPARTMENT_SEED, Department

    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        session.add_all(Department(id=i, code=c, name=n) for i, c, n in DEPARTMENT_SEED)
        await session.commit()
    return engine, factory


async def _make(session, spec):
    from app.intelligence.models import AIAnalysis, ComplaintEmbedding
    from app.modules.complaints.models import Complaint

    n = next(_seq)
    lat, lon = _offset(0.0, spec["east_m"])
    c = Complaint(reference=f"CS-2026-P{n:07d}", submission_type="citizen", description=DESCRIPTIONS[spec["domain"]],
                  status="awaiting_review", latitude=lat, longitude=lon, gps_accuracy_m=5.0,
                  received_at=T0 + timedelta(hours=spec["hours"]), ai_status="complete")
    session.add(c)
    await session.flush()
    session.add(AIAnalysis(complaint_id=c.id, kind="classification", version=1, status="ok",
                           result={"candidates": [{"domain": spec["domain"], "confidence": 0.9}],
                                   "uncertain": spec["uncertain"]}))
    if spec["vector"] is not None:
        v = [0.0] * DIMS
        v[spec["vector"]] = 1.0
        session.add(ComplaintEmbedding(complaint_id=c.id, analysis_version=1, model="test-fixed-vectors",
                                       dims=DIMS, embedding=v, text_sha256="0" * 64, source="description"))
    await session.commit()
    return c.id


async def _max_active_per_complaint(session) -> int:
    from app.modules.incidents.models import IncidentComplaint

    counts = (await session.execute(
        select(func.count()).select_from(IncidentComplaint)
        .where(IncidentComplaint.removed_at.is_(None)).group_by(IncidentComplaint.complaint_id)
    )).scalars().all()
    return max(counts, default=0)


# Feature: complaint-correlation, Property 4: Single active membership
# **Validates: Requirements 3.6**
@DB
@given(st.lists(complaint_spec, min_size=2, max_size=3), st.lists(operation, min_size=1, max_size=10))
def test_property_single_active_membership(initial, ops):
    from app.intelligence.correlation.engine import correlate_complaint
    from app.modules.incidents import repository as repo

    async def scenario():
        engine, factory = await _fresh_db()
        try:
            async with factory() as s:
                ids = [await _make(s, spec) for spec in initial]
                for kind, arg in ops:
                    if kind == "add":
                        ids.append(await _make(s, arg))
                    elif kind == "run":
                        await correlate_complaint(s, ids[arg % len(ids)], config=CFG)
                    elif kind == "manual":
                        # A second active membership must be refused by the database.
                        cid = ids[arg % len(ids)]
                        had = await repo.active_membership(s, cid)
                        incident = await repo.create_incident(s, domains=["roads"])
                        try:
                            await repo.add_membership(s, incident_id=incident.id, complaint_id=cid,
                                                      source="approved", reason="property test")
                            assert had is None
                        except IntegrityError:
                            assert had is not None
                        await s.commit()
                    elif kind == "remove":
                        m = await repo.active_membership(s, ids[arg % len(ids)])
                        if m is not None:
                            await repo.remove_membership(s, m, reason="property test split")
                            await s.commit()
                    assert await _max_active_per_complaint(s) <= 1, (kind, arg)
        finally:
            await engine.dispose()

    asyncio.run(scenario())
