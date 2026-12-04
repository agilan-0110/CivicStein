"""
Deterministic, explainable incident priority (Spec 07, Requirement 5).

Pure module: no database, network or model calls. The reasoning service builds
``PriorityInputs`` from stored complaint data, deterministic Candidate_Risks and
rule tables; this module only applies the rules below.

The score is a heuristic, not a probability or an official commitment.

Missing-signal policy:
  * core components (severity, cascading_risk, public_safety, waiting_time)
    count as 0 when missing and keep their weight;
  * optional components (affected_population, critical_infrastructure,
    recurrence) are excluded from the denominator when missing. Absence of a
    critical facility or of prior incidents is not evidence.

Safety_Override rules use simple case-insensitive substring matching with no
negation handling ("no live wire" still matches). This errs toward escalation.
Group rules (two term groups) match when each group appears in any member text
of the incident. The Tamil terms are a starting list pending review by a Tamil
speaker.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

# Validators live in config so Settings can reject bad weights at startup
# without importing the intelligence package.
from app.core.config import validate_band_thresholds, validate_priority_weights
from app.core.timeutil import as_utc

RULES_VERSION = "2026.12-s1"
SAFETY_RULES_VERSION = RULES_VERSION
HEURISTIC_LABEL = "Heuristic priority, not an official commitment"
SAFETY_MESSAGE = "Keep away from the hazard and contact emergency or utility services."

Band = Literal["critical", "high", "moderate", "low"]
BANDS: tuple[Band, ...] = ("critical", "high", "moderate", "low")
BAND_RANK: dict[str, int] = {"critical": 3, "high": 2, "moderate": 1, "low": 0}

CORE_COMPONENTS = ("severity", "cascading_risk", "public_safety", "waiting_time")
OPTIONAL_COMPONENTS = ("affected_population", "critical_infrastructure", "recurrence")
COMPONENTS = (
    "severity",
    "cascading_risk",
    "public_safety",
    "affected_population",
    "critical_infrastructure",
    "recurrence",
    "waiting_time",
)

DOMAIN_SEVERITY_BASE: dict[str, float] = {
    "electricity": 0.8,
    "roads": 0.6,
    "water_supply": 0.6,
    "drainage": 0.5,
    "streetlights": 0.4,
}
HAZARD_BONUS = 0.2
MULTI_DOMAIN_BONUS = 0.1

RISK_CAP_VALUE: dict[str, float] = {"low": 0.25, "moderate": 0.5, "high": 0.75, "critical": 1.0}

SAFETY_OVERRIDE_SCORE = 1.0
SAFETY_CONCERN_SCORE = 0.7
SAFETY_EXCEPTION_SCORE = 0.3
SAFETY_CONCERN_FLAGS = frozenset({"possible_safety_concern", "visible_hazards"})

CRITICAL_FACILITY_TERMS: tuple[str, ...] = (
    "hospital",
    "school",
    "substation",
    "transformer",
    "trunk main",
    "bridge",
    "மருத்துவமனை",
    "பள்ளி",
)
RECURRENCE_FULL_COUNT = 3


@dataclass(frozen=True)
class SafetyRule:
    """All groups must match (each group: any term). Terms are casefolded."""

    code: str
    groups: tuple[tuple[str, ...], ...]


SAFETY_RULES: tuple[SafetyRule, ...] = (
    SafetyRule(
        "live_electrical_hazard",
        ((
            "live wire", "exposed wire", "fallen wire", "hanging wire", "snapped wire",
            "electric shock", "electrocution",
            "மின்கம்பி அறுந்து", "மின் அதிர்ச்சி",
        ),),
    ),
    SafetyRule(
        "electrical_near_water",
        (
            ("sparking", "sparks", "current leak", "மின்சாரம் கசிவு"),
            ("water", "flood", "waterlogging", "puddle", "மழைநீர்", "வெள்ளம்"),
        ),
    ),
    SafetyRule(
        "collapse_or_sinkhole",
        ((
            "sinkhole", "cave-in", "caved in", "road collapse", "collapsed road",
            "ground collapse",
        ),),
    ),
    SafetyRule(
        "deep_water_over_electrical",
        (
            ("waterlogging", "flooded", "submerged", "knee-deep", "waist-deep"),
            (
                "transformer", "junction box", "feeder pillar", "electric pole",
                "streetlight pole", "meter box",
            ),
        ),
    ),
)
CRITICAL_RISK_RULE = "critical_risk_path"


# ---------------------------------------------------------------------- #
# Inputs and configuration
# ---------------------------------------------------------------------- #


@dataclass(frozen=True)
class MemberSignal:
    """Stored, server-side signals for one active member complaint."""

    complaint_reference: str
    domain: str | None
    received_at: datetime
    flags: frozenset[str] = frozenset()
    hazards: tuple[str, ...] = ()
    has_safety_exception: bool = False
    # Original description plus stored English text; never leaves the server.
    local_text: str = ""


@dataclass(frozen=True)
class RiskSignal:
    """A deterministic Candidate_Risk reduced to what priority needs."""

    ref: str
    severity_cap: Literal["low", "moderate", "high", "critical"]
    consequence: str = ""


@dataclass(frozen=True)
class PriorityInputs:
    members: tuple[MemberSignal, ...]
    now: datetime
    candidate_risks: tuple[RiskSignal, ...] = ()
    matched_asset_node_ids: tuple[str, ...] = ()
    # Other incidents nearby sharing a domain in the prior 365 days; None = no centroid.
    prior_incident_count: int | None = None


@dataclass(frozen=True)
class PriorityConfig:
    weights: Mapping[str, float]
    band_critical: float = 80.0
    band_high: float = 60.0
    band_moderate: float = 35.0
    waiting_full_hours: float = 168.0

    @classmethod
    def from_settings(cls, settings: Any) -> "PriorityConfig":
        return cls(
            weights={
                "severity": settings.PRIORITY_W_SEVERITY,
                "cascading_risk": settings.PRIORITY_W_CASCADING,
                "public_safety": settings.PRIORITY_W_SAFETY,
                "affected_population": settings.PRIORITY_W_POPULATION,
                "critical_infrastructure": settings.PRIORITY_W_CRITICAL_INFRA,
                "recurrence": settings.PRIORITY_W_RECURRENCE,
                "waiting_time": settings.PRIORITY_W_WAITING,
            },
            band_critical=settings.PRIORITY_BAND_CRITICAL,
            band_high=settings.PRIORITY_BAND_HIGH,
            band_moderate=settings.PRIORITY_BAND_MODERATE,
            waiting_full_hours=settings.PRIORITY_WAITING_FULL_HOURS,
        )


# ---------------------------------------------------------------------- #
# Outputs
# ---------------------------------------------------------------------- #


@dataclass(frozen=True)
class ComponentScore:
    score: float | None
    kind: Literal["core", "optional"]
    evidence: tuple[str, ...] = ()

    @property
    def missing(self) -> bool:
        return self.score is None


@dataclass(frozen=True)
class SafetyOverride:
    codes: tuple[str, ...]
    matched_terms: tuple[str, ...]
    complaint_references: tuple[str, ...]
    message: str = SAFETY_MESSAGE

    def as_dict(self) -> dict[str, Any]:
        return {
            "codes": list(self.codes),
            "matched_terms": list(self.matched_terms),
            "complaint_references": list(self.complaint_references),
            "message": self.message,
        }


@dataclass(frozen=True)
class PriorityResult:
    score: float
    band: Band
    components: dict[str, dict[str, Any]]
    missing_signals: tuple[str, ...]
    override: SafetyOverride | None
    rules_version: str = RULES_VERSION
    label: str = HEURISTIC_LABEL
    computed_band: Band = field(default="low")

    def as_dict(self) -> dict[str, Any]:
        """JSON-serializable form stored in ``incident_intelligence.priority``."""
        return {
            "score": self.score,
            "band": self.band,
            "computed_band": self.computed_band,
            "components": self.components,
            "missing_signals": list(self.missing_signals),
            "override": self.override.as_dict() if self.override else None,
            "rules_version": self.rules_version,
            "label": self.label,
        }


# ---------------------------------------------------------------------- #
# Rules
# ---------------------------------------------------------------------- #


def _clip(value: float) -> float:
    return max(0.0, min(1.0, value))


def _has_hazard(member: MemberSignal) -> bool:
    return bool(member.hazards) or "visible_hazards" in member.flags


def evaluate_safety_override(inputs: PriorityInputs) -> SafetyOverride | None:
    codes: list[str] = []
    terms: list[str] = []
    refs: list[str] = []
    texts = [(m.complaint_reference, m.local_text.casefold()) for m in inputs.members]
    for rule in SAFETY_RULES:
        rule_terms: list[str] = []
        rule_refs: list[str] = []
        matched_all = True
        for group in rule.groups:
            group_hit = False
            for term in group:
                needle = term.casefold()
                hit_refs = [ref for ref, text in texts if needle in text]
                if hit_refs:
                    group_hit = True
                    rule_terms.append(term)
                    rule_refs.extend(hit_refs)
            if not group_hit:
                matched_all = False
                break
        if matched_all:
            codes.append(rule.code)
            terms.extend(rule_terms)
            refs.extend(rule_refs)
    critical = [r for r in inputs.candidate_risks if r.severity_cap == "critical"]
    if critical:
        codes.append(CRITICAL_RISK_RULE)
        terms.extend(r.consequence or r.ref for r in critical)
    if not codes:
        return None
    return SafetyOverride(
        codes=tuple(codes),
        matched_terms=tuple(dict.fromkeys(terms)),
        complaint_references=tuple(sorted(set(refs))),
    )


def _severity(inputs: PriorityInputs) -> ComponentScore:
    domains = sorted({m.domain for m in inputs.members if m.domain})
    if not domains:
        return ComponentScore(0.0, "core", ("no domain",))
    base = max(DOMAIN_SEVERITY_BASE.get(d, 0.0) for d in domains)
    evidence = [f"domains: {', '.join(domains)}"]
    score = base
    if any(_has_hazard(m) for m in inputs.members):
        score += HAZARD_BONUS
        evidence.append("visible hazard reported")
    if len(domains) >= 2:
        score += MULTI_DOMAIN_BONUS
        evidence.append("multiple domains")
    return ComponentScore(_clip(score), "core", tuple(evidence))


def _cascading(inputs: PriorityInputs) -> ComponentScore:
    if not inputs.candidate_risks:
        return ComponentScore(0.0, "core", ("no candidate risk",))
    top = max(inputs.candidate_risks, key=lambda r: RISK_CAP_VALUE[r.severity_cap])
    return ComponentScore(
        RISK_CAP_VALUE[top.severity_cap],
        "core",
        (f"highest candidate risk cap: {top.severity_cap} ({top.ref})",),
    )


def _public_safety(inputs: PriorityInputs, override: SafetyOverride | None) -> ComponentScore:
    if override is not None:
        return ComponentScore(SAFETY_OVERRIDE_SCORE, "core", ("safety override",) + override.codes)
    if any(m.flags & SAFETY_CONCERN_FLAGS or m.hazards for m in inputs.members):
        return ComponentScore(SAFETY_CONCERN_SCORE, "core", ("safety concern or visible hazard flag",))
    if any(m.has_safety_exception for m in inputs.members):
        return ComponentScore(SAFETY_EXCEPTION_SCORE, "core", ("safety exception recorded",))
    return ComponentScore(0.0, "core", ("no safety signal",))


def _waiting(inputs: PriorityInputs, config: PriorityConfig) -> ComponentScore:
    if not inputs.members:
        return ComponentScore(0.0, "core", ("no active members",))
    now = as_utc(inputs.now)
    oldest = min(as_utc(m.received_at) for m in inputs.members)
    hours = max(0.0, (now - oldest).total_seconds() / 3600.0)
    score = min(1.0, hours / config.waiting_full_hours)
    return ComponentScore(score, "core", (f"oldest report waiting {hours:.1f} h",))


def _critical_infrastructure(inputs: PriorityInputs) -> ComponentScore:
    haystacks = [m.local_text.casefold() for m in inputs.members]
    haystacks += [node.casefold().replace("_", " ") for node in inputs.matched_asset_node_ids]
    hits = [t for t in CRITICAL_FACILITY_TERMS if any(t.casefold() in h for h in haystacks)]
    if not hits:
        return ComponentScore(None, "optional", ("no critical facility mentioned",))
    return ComponentScore(1.0, "optional", (f"critical facility terms: {', '.join(hits)}",))


def _recurrence(inputs: PriorityInputs) -> ComponentScore:
    n = inputs.prior_incident_count
    if not n:
        return ComponentScore(None, "optional", ("no prior nearby incident found",))
    return ComponentScore(
        min(1.0, n / RECURRENCE_FULL_COUNT), "optional", (f"{n} prior nearby incident(s)",)
    )


def _population() -> ComponentScore:
    return ComponentScore(None, "optional", ("no population data source in this phase",))


def score_components(
    inputs: PriorityInputs, config: PriorityConfig, override: SafetyOverride | None
) -> dict[str, ComponentScore]:
    return {
        "severity": _severity(inputs),
        "cascading_risk": _cascading(inputs),
        "public_safety": _public_safety(inputs, override),
        "affected_population": _population(),
        "critical_infrastructure": _critical_infrastructure(inputs),
        "recurrence": _recurrence(inputs),
        "waiting_time": _waiting(inputs, config),
    }


def band_for(score: float, config: PriorityConfig) -> Band:
    if score >= config.band_critical:
        return "critical"
    if score >= config.band_high:
        return "high"
    if score >= config.band_moderate:
        return "moderate"
    return "low"


def combine(
    components: Mapping[str, ComponentScore],
    config: PriorityConfig,
    override: SafetyOverride | None = None,
) -> PriorityResult:
    """Apply the weights and missing-signal policy to component scores."""
    numerator = 0.0
    denominator = 0.0
    out: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    for name in COMPONENTS:
        comp = components[name]
        weight = float(config.weights[name])
        if comp.missing:
            missing.append(name)
        if comp.missing and comp.kind == "optional":
            pass  # excluded from the denominator
        else:
            value = 0.0 if comp.score is None else _clip(comp.score)
            numerator += weight * value
            denominator += weight
        out[name] = {
            "score": None if comp.score is None else round(_clip(comp.score), 4),
            "weight": weight,
            "kind": comp.kind,
            "missing": comp.missing,
            "evidence": list(comp.evidence),
        }
    raw = numerator / denominator if denominator > 0 else 0.0
    score = round(100.0 * _clip(raw), 1)
    computed = band_for(score, config)
    band: Band = "critical" if override is not None else computed
    return PriorityResult(
        score=score,
        band=band,
        components=out,
        missing_signals=tuple(missing),
        override=override,
        computed_band=computed,
    )


def compute_priority(inputs: PriorityInputs, settings: Any) -> PriorityResult:
    """Compute the deterministic priority. ``settings`` is Settings or PriorityConfig."""
    config = settings if isinstance(settings, PriorityConfig) else PriorityConfig.from_settings(settings)
    override = evaluate_safety_override(inputs)
    return combine(score_components(inputs, config, override), config, override)


def sort_key(band: str | None, score: float | None) -> tuple[int, float]:
    """Lists sort by band rank, then score (descending when used with reverse=True)."""
    return (BAND_RANK.get(band or "", -1), score if score is not None else -1.0)


__all__: Sequence[str] = (
    "BANDS",
    "BAND_RANK",
    "HEURISTIC_LABEL",
    "RULES_VERSION",
    "SAFETY_MESSAGE",
    "SAFETY_RULES",
    "SAFETY_RULES_VERSION",
    "ComponentScore",
    "MemberSignal",
    "PriorityConfig",
    "PriorityInputs",
    "PriorityResult",
    "RiskSignal",
    "SafetyOverride",
    "band_for",
    "combine",
    "compute_priority",
    "evaluate_safety_override",
    "score_components",
    "sort_key",
    "validate_band_thresholds",
    "validate_priority_weights",
)
