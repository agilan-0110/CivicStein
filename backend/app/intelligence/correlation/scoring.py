"""Explainable, deterministic correlation scoring (pure, DB-free).

Every component is in [0, 1] or missing. Missing spatial, dependency, semantic
and temporal signals count as zero but keep their weight; only missing history
is dropped from the denominator, because absent history is not negative
evidence. The total is a heuristic ranking score, not a calibrated probability.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Final, Iterable, Mapping, Sequence

from pydantic import BaseModel, Field

from app.intelligence.correlation.rules import (
    RULES_VERSION,
    keyword_categories,
    rule_strength,
)

ENGINE_VERSION: Final = "2026.12-e1"
AI_MIN_CONFIDENCE: Final = 0.3
CONFIDENCE_SATURATION: Final = 0.8
SEMANTIC_FLOOR: Final = 0.2
SEMANTIC_SPAN: Final = 0.6
HISTORY_SATURATION: Final = 3
HEURISTIC_NOTE: Final = (
    "Scores are explainable heuristics, not probabilities. A high score suggests "
    "complaints may be related; it does not establish a root cause or authorize a repair."
)
EARTH_RADIUS_M: Final = 6_371_008.8

CORE_COMPONENTS: Final = ("spatial", "dependency", "semantic", "temporal")
COMPONENTS: Final = CORE_COMPONENTS + ("history",)


# ------------------------------------------------------------------ #
# Configuration
# ------------------------------------------------------------------ #


@dataclass(frozen=True)
class ScoringConfig:
    radius_m: float = 100.0
    window_hours: float = 336.0
    w_spatial: float = 0.30
    w_dependency: float = 0.30
    w_semantic: float = 0.25
    w_temporal: float = 0.10
    w_history: float = 0.05
    record_threshold: float = 0.30
    proposal_threshold: float = 0.55
    min_dependency: float = 0.40
    auto_threshold: float = 0.80
    auto_min_spatial: float = 0.60
    auto_min_semantic: float = 0.60
    auto_min_temporal: float = 0.50
    auto_min_category_confidence: float = 0.70
    auto_min_category_margin: float = 0.20

    @classmethod
    def from_settings(cls, settings: Any | None = None) -> "ScoringConfig":
        if settings is None:
            from app.core.config import get_settings

            settings = get_settings()
        return cls(
            radius_m=settings.CORRELATION_RADIUS_M,
            window_hours=settings.CORRELATION_WINDOW_HOURS,
            w_spatial=settings.CORRELATION_W_SPATIAL,
            w_dependency=settings.CORRELATION_W_DEPENDENCY,
            w_semantic=settings.CORRELATION_W_SEMANTIC,
            w_temporal=settings.CORRELATION_W_TEMPORAL,
            w_history=settings.CORRELATION_W_HISTORY,
            record_threshold=settings.CORRELATION_RECORD_THRESHOLD,
            proposal_threshold=settings.CORRELATION_PROPOSAL_THRESHOLD,
            min_dependency=settings.CORRELATION_MIN_DEPENDENCY,
            auto_threshold=settings.CORRELATION_AUTO_THRESHOLD,
            auto_min_category_confidence=settings.CORRELATION_AUTO_MIN_CATEGORY_CONFIDENCE,
            auto_min_category_margin=settings.CORRELATION_AUTO_MIN_CATEGORY_MARGIN,
        )

    def weight(self, name: str) -> float:
        return float(getattr(self, f"w_{name}"))


# ------------------------------------------------------------------ #
# Inputs and outputs
# ------------------------------------------------------------------ #


@dataclass(frozen=True)
class ComplaintSignals:
    """Signals for one complaint. Any field may be None when unavailable.

    `categories` merges AI candidates and local keyword matches and feeds the
    dependency score. `ai_categories` holds only the AI classification's own
    candidate confidences (unfiltered); it is used for the auto-grouping
    category gate, so keyword-only categories can never auto-approve.
    """

    created_at: datetime | None = None
    latitude: float | None = None
    longitude: float | None = None
    accuracy_m: float | None = None
    categories: Mapping[str, float] = field(default_factory=dict)
    uncertain: bool = False
    embedding: Sequence[float] | None = None
    ai_categories: Mapping[str, float] = field(default_factory=dict)


class CategoryProfile(BaseModel):
    """The AI classification summary used by the auto-grouping category gate."""

    ai_top_domain: str | None = None
    ai_top_confidence: float | None = None
    ai_margin: float | None = None  # top minus second; equals top with one candidate
    ai_candidates: int = 0


def category_profile(s: ComplaintSignals) -> CategoryProfile:
    ranked = sorted(
        ((d, _clip01(float(c))) for d, c in s.ai_categories.items()
         if isinstance(c, (int, float)) and math.isfinite(c)),
        key=lambda t: (-t[1], t[0]),
    )
    if not ranked:
        return CategoryProfile()
    top_d, top_c = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    return CategoryProfile(ai_top_domain=top_d, ai_top_confidence=top_c,
                           ai_margin=max(0.0, top_c - second), ai_candidates=len(ranked))


class ComponentScore(BaseModel):
    name: str
    value: float | None = Field(default=None, ge=0, le=1)
    weight: float
    missing: bool
    explanation: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class ScoreBreakdown(BaseModel):
    engine_version: str = ENGINE_VERSION
    rules_version: str = RULES_VERSION
    components: dict[str, ComponentScore]
    missing: list[str]
    total: float = Field(ge=0, le=1)
    distance_m: float | None = None
    within_radius: bool = False
    within_window: bool = False
    best_domains: tuple[str, str] | None = None
    cross_category: bool = False
    uncertain: bool = False
    category_new: CategoryProfile = Field(default_factory=CategoryProfile)
    category_related: CategoryProfile = Field(default_factory=CategoryProfile)
    note: str = HEURISTIC_NOTE

    def value(self, name: str) -> float | None:
        return self.components[name].value


def _clip01(x: float) -> float:
    return 0.0 if x <= 0 else 1.0 if x >= 1 else float(x)


# ------------------------------------------------------------------ #
# Component scores
# ------------------------------------------------------------------ #


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def _valid_coords(lat: float | None, lon: float | None) -> bool:
    return (
        lat is not None and lon is not None
        and math.isfinite(lat) and math.isfinite(lon)
        and -90 <= lat <= 90 and -180 <= lon <= 180
    )


def spatial_score(a: ComplaintSignals, b: ComplaintSignals, cfg: ScoringConfig) -> ComponentScore:
    w = cfg.w_spatial
    if not (_valid_coords(a.latitude, a.longitude) and _valid_coords(b.latitude, b.longitude)):
        return ComponentScore(
            name="spatial", weight=w, missing=True,
            explanation="Coordinates unavailable for one or both complaints; counted as 0.",
        )
    d = haversine_m(a.latitude, a.longitude, b.latitude, b.longitude)  # type: ignore[arg-type]
    acc = max(0.0, a.accuracy_m or 0.0) + max(0.0, b.accuracy_m or 0.0)
    slack = min(acc, cfg.radius_m / 2)
    d_eff = max(0.0, d - slack)
    value = _clip01(1 - d_eff / cfg.radius_m)
    return ComponentScore(
        name="spatial", value=value, weight=w, missing=False,
        explanation=(
            f"{d:.0f} m apart; {slack:.0f} m GPS-accuracy allowance; "
            f"{'within' if value > 0 else 'beyond'} the {cfg.radius_m:.0f} m radius."
        ),
        evidence={"distance_m": round(d, 1), "accuracy_slack_m": round(slack, 1),
                  "effective_distance_m": round(d_eff, 1), "radius_m": cfg.radius_m},
    )


def build_categories(
    ai_candidates: Iterable[Mapping[str, Any]] | None, text: str | None
) -> dict[str, float]:
    """Merge AI candidates (confidence >= 0.3) with local keyword categories (0.5)."""
    merged: dict[str, float] = {}
    for cand in ai_candidates or ():
        domain, conf = cand.get("domain"), cand.get("confidence")
        if isinstance(domain, str) and isinstance(conf, (int, float)) and conf >= AI_MIN_CONFIDENCE:
            merged[domain] = max(merged.get(domain, 0.0), _clip01(float(conf)))
    for domain, conf in keyword_categories(text).items():
        merged[domain] = max(merged.get(domain, 0.0), conf)
    return merged


def ai_category_confidences(ai_candidates: Iterable[Mapping[str, Any]] | None) -> dict[str, float]:
    """AI classification candidates only (no keywords, no confidence floor)."""
    out: dict[str, float] = {}
    for cand in ai_candidates or ():
        if not isinstance(cand, Mapping):
            continue
        domain, conf = cand.get("domain"), cand.get("confidence")
        if (isinstance(domain, str) and isinstance(conf, (int, float)) and not isinstance(conf, bool)
                and math.isfinite(conf)):
            out[domain] = max(out.get(domain, 0.0), _clip01(float(conf)))
    return out


def _saturate(conf: float) -> float:
    return min(1.0, max(0.0, conf) / CONFIDENCE_SATURATION)


def dependency_score(a: ComplaintSignals, b: ComplaintSignals, cfg: ScoringConfig) -> ComponentScore:
    w = cfg.w_dependency
    if not a.categories or not b.categories:
        return ComponentScore(
            name="dependency", weight=w, missing=True,
            explanation="No category for one or both complaints; counted as 0.",
        )
    best = 0.0
    best_pair: tuple[str, str] | None = None
    for da, ca in sorted(a.categories.items()):
        for db, cb in sorted(b.categories.items()):
            s = rule_strength(da, db) * min(_saturate(ca), _saturate(cb))
            # Ties prefer a same-domain pair (more conservative explanation).
            if s > best or (s == best and s > 0 and da == db and best_pair and best_pair[0] != best_pair[1]):
                best, best_pair = s, (da, db)
    value = _clip01(best)
    if best_pair is None:
        explanation = "No dependency rule connects the complaint categories."
    else:
        explanation = (
            f"Best candidate relationship {best_pair[0]} MAY_RELATE_TO {best_pair[1]} "
            f"(strength {rule_strength(*best_pair):.2f}); a candidate, not a cause."
        )
    return ComponentScore(
        name="dependency", value=value, weight=w, missing=False, explanation=explanation,
        evidence={"best_domains": list(best_pair) if best_pair else None,
                  "categories_a": dict(a.categories), "categories_b": dict(b.categories),
                  "rules_version": RULES_VERSION},
    )


def cosine(u: Sequence[float], v: Sequence[float]) -> float | None:
    if len(u) != len(v) or not u:
        return None
    dot = sum(x * y for x, y in zip(u, v))
    nu = math.sqrt(sum(x * x for x in u))
    nv = math.sqrt(sum(y * y for y in v))
    if nu == 0 or nv == 0:
        return None
    return dot / (nu * nv)


def semantic_from_cosine(cos: float) -> float:
    return _clip01((cos - SEMANTIC_FLOOR) / SEMANTIC_SPAN)


def semantic_score(a: ComplaintSignals, b: ComplaintSignals, cfg: ScoringConfig) -> ComponentScore:
    w = cfg.w_semantic
    cos = cosine(a.embedding, b.embedding) if a.embedding and b.embedding else None
    if cos is None:
        return ComponentScore(
            name="semantic", weight=w, missing=True,
            explanation="Text embedding unavailable for one or both complaints; counted as 0.",
        )
    value = semantic_from_cosine(cos)
    return ComponentScore(
        name="semantic", value=value, weight=w, missing=False,
        explanation=f"Text cosine similarity {cos:.2f}.",
        evidence={"cosine": round(cos, 4)},
    )


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def temporal_score(a: ComplaintSignals, b: ComplaintSignals, cfg: ScoringConfig) -> ComponentScore:
    w = cfg.w_temporal
    if a.created_at is None or b.created_at is None:
        return ComponentScore(
            name="temporal", weight=w, missing=True,
            explanation="Report time unavailable for one or both complaints; counted as 0.",
        )
    dt_h = abs((_utc(a.created_at) - _utc(b.created_at)).total_seconds()) / 3600
    value = _clip01(1 - dt_h / cfg.window_hours)
    within = dt_h <= cfg.window_hours
    return ComponentScore(
        name="temporal", value=value, weight=w, missing=False,
        explanation=(f"Reported {dt_h:.1f} h apart; "
                     f"{'within' if within else 'outside'} the {cfg.window_hours:.0f} h window."),
        evidence={"hours_apart": round(dt_h, 2), "window_hours": cfg.window_hours},
    )


def history_score(prior_incidents: int | None, cfg: ScoringConfig) -> ComponentScore:
    """Prior incidents within 2R in the last 365 days containing both domains."""
    w = cfg.w_history
    if not prior_incidents or prior_incidents <= 0:
        return ComponentScore(
            name="history", weight=w, missing=True,
            explanation="No prior nearby incidents; history is excluded, not counted against.",
        )
    value = min(1.0, prior_incidents / HISTORY_SATURATION)
    return ComponentScore(
        name="history", value=value, weight=w, missing=False,
        explanation=f"{prior_incidents} prior nearby incident(s) involved both domains.",
        evidence={"prior_incidents": prior_incidents},
    )


# ------------------------------------------------------------------ #
# Total and breakdown
# ------------------------------------------------------------------ #


def combine(components: Mapping[str, ComponentScore], cfg: ScoringConfig) -> float:
    """Weighted mean; missing core signals count as 0, missing history is dropped."""
    num = 0.0
    den = 0.0
    for name in COMPONENTS:
        comp = components[name]
        if name == "history" and comp.missing:
            continue
        w = cfg.weight(name)
        den += w
        if not comp.missing and comp.value is not None:
            num += w * comp.value
    return _clip01(num / den) if den > 0 else 0.0


def score_pair(
    new: ComplaintSignals,
    related: ComplaintSignals,
    *,
    prior_incidents: int | None = None,
    config: ScoringConfig | None = None,
) -> ScoreBreakdown:
    cfg = config or ScoringConfig()
    comps = {
        "spatial": spatial_score(new, related, cfg),
        "dependency": dependency_score(new, related, cfg),
        "semantic": semantic_score(new, related, cfg),
        "temporal": temporal_score(new, related, cfg),
        "history": history_score(prior_incidents, cfg),
    }
    best = comps["dependency"].evidence.get("best_domains")
    best_domains = (best[0], best[1]) if best else None
    sp, tp = comps["spatial"], comps["temporal"]
    return ScoreBreakdown(
        components=comps,
        missing=[n for n in COMPONENTS if comps[n].missing],
        total=combine(comps, cfg),
        distance_m=sp.evidence.get("distance_m"),
        within_radius=not sp.missing and (sp.value or 0) > 0,
        within_window=not tp.missing and tp.evidence["hours_apart"] <= cfg.window_hours,
        best_domains=best_domains,
        cross_category=bool(best_domains and best_domains[0] != best_domains[1]),
        uncertain=new.uncertain or related.uncertain,
        category_new=category_profile(new),
        category_related=category_profile(related),
    )


# ------------------------------------------------------------------ #
# Threshold helpers (pure)
# ------------------------------------------------------------------ #


def is_recordable(b: ScoreBreakdown, cfg: ScoringConfig | None = None) -> bool:
    cfg = cfg or ScoringConfig()
    return b.total >= cfg.record_threshold


def is_proposal_eligible(b: ScoreBreakdown, cfg: ScoringConfig | None = None) -> bool:
    """Requires radius, window, minimum dependency and the proposal threshold.

    Proximity alone fails the dependency check; text alone fails the radius check.
    """
    cfg = cfg or ScoringConfig()
    dep = b.value("dependency")
    base = (
        b.within_radius
        and b.within_window
        and dep is not None
        and dep > 0
        and dep >= cfg.min_dependency
        and b.total >= cfg.proposal_threshold
    )
    if not base:
        return False
    if b.components["semantic"].missing:
        # Without text similarity, spatial, dependency and temporal must each stand
        # on their own: spatial > 0 within the radius (checked above), dependency at
        # least the minimum (checked above) and temporal present and > 0 within the
        # window. The total already counts semantic as 0. Never auto-approved.
        sp, tp = b.value("spatial"), b.value("temporal")
        return sp is not None and sp > 0 and tp is not None and tp > 0
    return True


def _side_category_blockers(
    side: str, profile: CategoryProfile, domain: str, cfg: ScoringConfig
) -> list[str]:
    if profile.ai_top_domain is None:
        return [f"{side}_category_keyword_only"]
    out: list[str] = []
    if profile.ai_top_domain != domain:
        out.append(f"{side}_shared_category_not_top_ai_category")
    if (profile.ai_top_confidence or 0.0) < cfg.auto_min_category_confidence:
        out.append(f"{side}_category_confidence_below_minimum")
    if (profile.ai_margin or 0.0) < cfg.auto_min_category_margin:
        out.append(f"{side}_category_margin_below_minimum")
    return out


def auto_blockers(
    b: ScoreBreakdown,
    cfg: ScoringConfig | None = None,
    *,
    new_has_active_membership: bool = False,
) -> list[str]:
    """Every auto-approval criterion the pair fails; empty means auto-eligible.

    A shared category alone never qualifies: the shared domain must be each
    complaint's top AI category with sufficient confidence and margin, and the
    spatial, semantic and temporal signals must each be present and strong.
    """
    cfg = cfg or ScoringConfig()
    out: list[str] = []
    if new_has_active_membership:
        out.append("new_complaint_already_grouped")
    if b.uncertain:
        out.append("uncertain_category")
    if b.best_domains is None:
        out.append("no_category_match")
    elif b.cross_category:
        out.append("cross_category")
    if not is_proposal_eligible(b, cfg):
        out.append("proposal_criteria_not_met")
    if b.total < cfg.auto_threshold:
        out.append("total_below_auto_threshold")
    for name, minimum in (("spatial", cfg.auto_min_spatial), ("semantic", cfg.auto_min_semantic),
                          ("temporal", cfg.auto_min_temporal)):
        v = b.value(name)
        if v is None:
            out.append(f"{name}_missing")
        elif v < minimum:
            out.append(f"{name}_below_auto_threshold")
    if b.best_domains is not None and not b.cross_category:
        domain = b.best_domains[0]
        out += _side_category_blockers("new", b.category_new, domain, cfg)
        out += _side_category_blockers("related", b.category_related, domain, cfg)
    return out


def is_auto_eligible(
    b: ScoreBreakdown,
    cfg: ScoringConfig | None = None,
    *,
    new_has_active_membership: bool = False,
) -> bool:
    """Strict same-domain auto-grouping. Cross-category pairs never qualify."""
    return not auto_blockers(b, cfg, new_has_active_membership=new_has_active_membership)


def meets_incident_quorum(eligible_members: int, active_members: int) -> bool:
    """Chaining guard: eligible against at least half of an incident's active members."""
    return active_members > 0 and 2 * eligible_members >= active_members
