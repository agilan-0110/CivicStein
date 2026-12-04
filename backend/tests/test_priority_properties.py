"""Spec 07 property tests for the deterministic Priority_Engine (Properties 10 to 14)."""

from __future__ import annotations

import os
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from app.intelligence.priority import (
    BAND_RANK,
    COMPONENTS,
    CORE_COMPONENTS,
    OPTIONAL_COMPONENTS,
    SAFETY_MESSAGE,
    SAFETY_RULES,
    ComponentScore,
    MemberSignal,
    PriorityConfig,
    PriorityInputs,
    RiskSignal,
    band_for,
    combine,
    compute_priority,
)

PBT = settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
DOMAINS = ["electricity", "roads", "water_supply", "drainage", "streetlights", None]
FLAGS = ["category_uncertain", "image_text_consistency", "visible_hazards", "possible_safety_concern"]
NEUTRAL_WORDS = ["pothole", "near", "the", "bus stop", "leak", "pipe", "dark", "lamp", "road", "drain", "smell"]
SAFETY_TERMS = sorted({t for rule in SAFETY_RULES for group in rule.groups for t in group})
CAPS = ["low", "moderate", "high", "critical"]


# ---------------------------------------------------------------------- #
# Strategies
# ---------------------------------------------------------------------- #

texts = st.lists(st.sampled_from(NEUTRAL_WORDS + SAFETY_TERMS), max_size=6).map(" ".join)
neutral_texts = st.lists(st.sampled_from(NEUTRAL_WORDS), max_size=6).map(" ".join)


def members(text_strategy=texts):
    return st.lists(
        st.builds(
            MemberSignal,
            complaint_reference=st.from_regex(r"CS-[0-9]{6}", fullmatch=True),
            domain=st.sampled_from(DOMAINS),
            received_at=st.floats(min_value=0, max_value=2000).map(lambda h: NOW - timedelta(hours=h)),
            flags=st.frozensets(st.sampled_from(FLAGS)),
            hazards=st.lists(st.sampled_from(["open_trench", "exposed_wire"]), max_size=2).map(tuple),
            has_safety_exception=st.booleans(),
            local_text=text_strategy,
        ),
        max_size=6,
    )


def risks(caps=CAPS):
    return st.lists(
        st.builds(RiskSignal, ref=st.from_regex(r"R[1-9]", fullmatch=True), severity_cap=st.sampled_from(caps)),
        max_size=4,
    ).map(tuple)


def inputs(text_strategy=texts, caps=CAPS):
    return st.builds(
        PriorityInputs,
        members=members(text_strategy).map(tuple),
        now=st.just(NOW),
        candidate_risks=risks(caps),
        matched_asset_node_ids=st.lists(
            st.sampled_from(["asset:water_main", "asset:transformer", "asset:road_surface"]), max_size=2
        ).map(tuple),
        prior_incident_count=st.one_of(st.none(), st.integers(min_value=0, max_value=10)),
    )


@st.composite
def configs(draw):
    raw = draw(st.lists(st.floats(min_value=0, max_value=1), min_size=7, max_size=7))
    assume(sum(raw) > 0.01)
    total = sum(raw)
    weights = dict(zip(COMPONENTS, (w / total for w in raw)))
    bands = sorted(draw(st.sets(st.integers(min_value=1, max_value=100), min_size=3, max_size=3)), reverse=True)
    return PriorityConfig(
        weights=weights,
        band_critical=float(bands[0]),
        band_high=float(bands[1]),
        band_moderate=float(bands[2]),
        waiting_full_hours=draw(st.floats(min_value=1, max_value=1000)),
    )


@st.composite
def component_sets(draw):
    out = {}
    for name in COMPONENTS:
        kind = "core" if name in CORE_COMPONENTS else "optional"
        score = draw(st.one_of(st.none(), st.floats(min_value=0, max_value=1)))
        out[name] = ComponentScore(score, kind)
    return out


# ---------------------------------------------------------------------- #
# Property 10
# ---------------------------------------------------------------------- #

# Feature: 07-root-cause-risk-priority, Property 10: Priority bounds, bands and determinism
@PBT
@given(inputs(), configs())
def test_property_10_priority_bounds_bands_and_determinism(priority_inputs, config):
    """**Validates: Requirements 5.3, 5.5, 5.7**"""
    result = compute_priority(priority_inputs, config)
    for name, comp in result.components.items():
        assert comp["weight"] == config.weights[name]
        assert comp["missing"] == (comp["score"] is None)
        if comp["score"] is not None:
            assert 0.0 <= comp["score"] <= 1.0
    assert 0.0 <= result.score <= 100.0
    assert result.computed_band == band_for(result.score, config)
    if result.override is None:
        assert result.band == band_for(result.score, config)
    else:
        assert result.band == "critical"
    assert result.label == "Heuristic priority, not an official commitment"
    assert set(result.missing_signals) == {n for n, c in result.components.items() if c["missing"]}
    assert "affected_population" in result.missing_signals
    assert compute_priority(priority_inputs, config) == result


# ---------------------------------------------------------------------- #
# Property 11
# ---------------------------------------------------------------------- #

@st.composite
def override_cases(draw):
    base = draw(inputs(text_strategy=neutral_texts, caps=["low", "moderate", "high"]))
    if draw(st.booleans()):
        rule = draw(st.sampled_from(SAFETY_RULES))
        phrase = " and ".join(draw(st.sampled_from(group)) for group in rule.groups)
        member = MemberSignal(
            complaint_reference="CS-999999",
            domain=draw(st.sampled_from(DOMAINS)),
            received_at=NOW - timedelta(hours=1),
            local_text=f"synthetic report: {phrase.upper() if draw(st.booleans()) else phrase}",
        )
        return replace(base, members=base.members + (member,)), rule.code
    critical = RiskSignal(ref="R9", severity_cap="critical", consequence="consequence:electric_shock")
    return replace(base, candidate_risks=base.candidate_risks + (critical,)), "critical_risk_path"


# Feature: 07-root-cause-risk-priority, Property 11: Safety override forces critical
@PBT
@given(override_cases(), configs())
def test_property_11_safety_override_forces_critical(case, config):
    """**Validates: Requirements 5.6**"""
    priority_inputs, code = case
    result = compute_priority(priority_inputs, config)
    assert result.band == "critical"
    assert result.override is not None
    assert code in result.override.codes
    assert result.override.message == SAFETY_MESSAGE
    if code != "critical_risk_path":
        assert "CS-999999" in result.override.complaint_references
    assert result.components["public_safety"]["score"] == 1.0


# ---------------------------------------------------------------------- #
# Property 12
# ---------------------------------------------------------------------- #

# Feature: 07-root-cause-risk-priority, Property 12: Priority is monotonic in severity
@PBT
@given(component_sets(), configs(), st.floats(min_value=0, max_value=1), st.floats(min_value=0, max_value=1))
def test_property_12_priority_monotonic_in_severity(components, config, a, b):
    """**Validates: Requirements 5.5**"""
    low, high = sorted((a, b))
    r_low = combine({**components, "severity": ComponentScore(low, "core")}, config)
    r_high = combine({**components, "severity": ComponentScore(high, "core")}, config)
    assert r_high.score >= r_low.score
    assert BAND_RANK[r_high.band] >= BAND_RANK[r_low.band]


# ---------------------------------------------------------------------- #
# Property 13
# ---------------------------------------------------------------------- #

def _expected(components, config):
    num = den = 0.0
    for name in COMPONENTS:
        comp = components[name]
        if comp.score is None and comp.kind == "optional":
            continue
        num += config.weights[name] * (comp.score or 0.0)
        den += config.weights[name]
    return round(100.0 * min(1.0, max(0.0, num / den if den > 0 else 0.0)), 1)


# Feature: 07-root-cause-risk-priority, Property 13: Missing-signal policy
@PBT
@given(
    component_sets(), configs(),
    st.sampled_from(OPTIONAL_COMPONENTS), st.sampled_from(CORE_COMPONENTS),
)
def test_property_13_missing_signal_policy(components, config, optional, core):
    """**Validates: Requirements 5.4**"""
    without_optional = {**components, optional: ComponentScore(None, "optional")}
    result = combine(without_optional, config)
    assert result.score == _expected(without_optional, config)
    assert optional in result.missing_signals
    assert result.components[optional]["weight"] == config.weights[optional]

    missing_core = combine({**components, core: ComponentScore(None, "core")}, config)
    zero_core = combine({**components, core: ComponentScore(0.0, "core")}, config)
    assert missing_core.score == zero_core.score
    assert core in missing_core.missing_signals


# ---------------------------------------------------------------------- #
# Property 14
# ---------------------------------------------------------------------- #

WEIGHT_FIELDS = (
    "PRIORITY_W_SEVERITY", "PRIORITY_W_CASCADING", "PRIORITY_W_SAFETY", "PRIORITY_W_POPULATION",
    "PRIORITY_W_CRITICAL_INFRA", "PRIORITY_W_RECURRENCE", "PRIORITY_W_WAITING",
)


def _make_settings(**overrides):
    from app.core.config import Settings

    env = {
        "DATABASE_URL": "postgresql+asyncpg://u:p@localhost:5432/db",
        "SECRET_KEY": "a-secret-key-that-is-long-enough-for-tests",
        **{k: repr(v) if isinstance(v, float) else str(v) for k, v in overrides.items()},
    }
    with patch.dict(os.environ, env, clear=True):
        return Settings(_env_file=None)


@st.composite
def weight_sets(draw):
    raw = draw(st.lists(st.floats(min_value=0, max_value=1), min_size=7, max_size=7))
    if draw(st.booleans()) and sum(raw) > 0.01:
        # Near the boundary: normalized weights with a small perturbation.
        total = sum(raw)
        eps = draw(st.floats(min_value=-0.003, max_value=0.003))
        raw = [w / total for w in raw]
        raw[0] = min(1.0, max(0.0, raw[0] + eps))
    return raw


# Feature: 07-root-cause-risk-priority, Property 14: Weight validation
@PBT
@given(weight_sets())
def test_property_14_weight_validation(weights):
    """**Validates: Requirements 5.2**"""
    overrides = dict(zip(WEIGHT_FIELDS, weights))
    accepted = abs(sum(weights) - 1.0) <= 0.001
    if accepted:
        settings_obj = _make_settings(**overrides)
        assert [getattr(settings_obj, f) for f in WEIGHT_FIELDS] == weights
    else:
        with pytest.raises(ValidationError, match="sum to 1"):
            _make_settings(**overrides)


def test_property_14_default_weights_sum_to_one():
    """**Validates: Requirements 5.2**"""
    settings_obj = _make_settings()
    assert abs(sum(getattr(settings_obj, f) for f in WEIGHT_FIELDS) - 1.0) <= 0.001
