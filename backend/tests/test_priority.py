"""Spec 07 unit tests for the deterministic Priority_Engine (synthetic phrases only)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.intelligence.priority import (
    HEURISTIC_LABEL,
    RULES_VERSION,
    SAFETY_MESSAGE,
    MemberSignal,
    PriorityConfig,
    PriorityInputs,
    RiskSignal,
    compute_priority,
)

pytestmark = pytest.mark.usefixtures("patched_env")

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def member(text="", *, ref="CS-000001", domain="roads", hours=1.0, **kw):
    return MemberSignal(
        complaint_reference=ref, domain=domain, received_at=NOW - timedelta(hours=hours),
        local_text=text, **kw,
    )


def run(*members, **kw):
    from app.core.config import get_settings

    return compute_priority(PriorityInputs(members=tuple(members), now=NOW, **kw), get_settings())


@pytest.mark.parametrize(
    ("code", "text"),
    [
        ("live_electrical_hazard", "Synthetic: a LIVE WIRE is hanging over the footpath"),
        ("live_electrical_hazard", "Synthetic: neighbour reported an electric shock near the pole"),
        ("live_electrical_hazard", "செயற்கை: தெருவில் மின்கம்பி அறுந்து கிடக்கிறது"),
        ("live_electrical_hazard", "செயற்கை: கம்பத்தில் மின் அதிர்ச்சி ஏற்பட்டது"),
        ("electrical_near_water", "Synthetic: sparking cable next to a big puddle"),
        ("electrical_near_water", "செயற்கை: மின்சாரம் கசிவு, சாலையில் மழைநீர் தேங்கியுள்ளது"),
        ("collapse_or_sinkhole", "Synthetic: a sinkhole opened in the middle of the lane"),
        ("collapse_or_sinkhole", "Synthetic: part of the road caved in after the rain"),
        ("deep_water_over_electrical", "Synthetic: knee-deep water around the transformer"),
        ("deep_water_over_electrical", "Synthetic: waterlogging covers the feeder pillar base"),
    ],
)
def test_each_override_rule_forces_critical(code, text):
    result = run(member(text, ref="CS-000042"))
    assert result.band == "critical"
    assert result.override is not None
    assert code in result.override.codes
    assert result.override.complaint_references == ("CS-000042",)
    assert result.override.matched_terms
    assert result.override.message == SAFETY_MESSAGE
    assert result.rules_version == RULES_VERSION == "2026.12-s1"
    assert result.as_dict()["override"]["message"] == SAFETY_MESSAGE


def test_group_rule_needs_both_groups():
    assert run(member("Synthetic: sparking streetlight cable")).override is None
    assert run(member("Synthetic: waterlogging on the main road")).override is None


def test_critical_candidate_risk_overrides():
    result = run(
        member("Synthetic: lamp not working", domain="streetlights"),
        candidate_risks=(RiskSignal("R1", "critical", "consequence:electric_shock"),),
    )
    assert result.band == "critical"
    assert result.override.codes == ("critical_risk_path",)
    assert "consequence:electric_shock" in result.override.matched_terms


def test_no_override_uses_computed_band_and_label():
    result = run(member("Synthetic: small pothole near bus stop"))
    assert result.override is None
    assert result.band == result.computed_band
    assert result.band in {"low", "moderate"}
    assert result.label == HEURISTIC_LABEL


def test_waiting_time_is_capped_at_one():
    result = run(member(hours=1000.0))
    assert result.components["waiting_time"]["score"] == 1.0
    half = run(member(hours=84.0))
    assert half.components["waiting_time"]["score"] == pytest.approx(0.5)
    future = run(member(hours=-5.0))  # clock skew never gives a negative score
    assert future.components["waiting_time"]["score"] == 0.0


@pytest.mark.parametrize("count", [0, None])
def test_recurrence_missing_without_prior_incidents(count):
    result = run(member(), prior_incident_count=count)
    assert result.components["recurrence"]["missing"] is True
    assert "recurrence" in result.missing_signals


def test_recurrence_present_and_capped():
    assert run(member(), prior_incident_count=1).components["recurrence"]["score"] == pytest.approx(1 / 3, abs=1e-4)
    assert run(member(), prior_incident_count=7).components["recurrence"]["score"] == 1.0


def test_population_always_missing():
    result = run(
        member("Synthetic: many families affected", ref="CS-1"),
        member(ref="CS-2"), member(ref="CS-3"),
        prior_incident_count=2,
    )
    assert result.components["affected_population"]["missing"] is True
    assert "affected_population" in result.missing_signals


def test_critical_infrastructure_from_text_or_asset_node():
    assert run(member("Synthetic: leak outside the school gate")).components[
        "critical_infrastructure"]["score"] == 1.0
    assert run(member("Synthetic: leak outside the பள்ளி")).components[
        "critical_infrastructure"]["score"] == 1.0
    assert run(member(), matched_asset_node_ids=("asset:transformer",)).components[
        "critical_infrastructure"]["score"] == 1.0
    assert run(member()).components["critical_infrastructure"]["missing"] is True


def test_severity_components():
    single = run(member(domain="drainage"))
    assert single.components["severity"]["score"] == pytest.approx(0.5)
    multi = run(
        member(domain="water_supply", ref="CS-1"),
        member(domain="roads", ref="CS-2", flags=frozenset({"visible_hazards"})),
    )
    assert multi.components["severity"]["score"] == pytest.approx(0.9)
    assert run().components["severity"]["score"] == 0.0


def test_public_safety_levels():
    assert run(member(flags=frozenset({"possible_safety_concern"}))).components[
        "public_safety"]["score"] == 0.7
    assert run(member(has_safety_exception=True)).components["public_safety"]["score"] == 0.3
    assert run(member()).components["public_safety"]["score"] == 0.0


def test_default_weighted_score_example():
    # severity 0.6, cascading 0.5, safety 0, waiting 168/168 = 1; optional all missing.
    result = run(
        member(hours=168.0),
        candidate_risks=(RiskSignal("R1", "moderate"),),
    )
    expected = round(100 * (0.25 * 0.6 + 0.25 * 0.5 + 0.20 * 0 + 0.05 * 1.0) / 0.75, 1)
    assert result.score == expected
    assert result.band == "moderate"


def test_config_from_settings_matches_defaults():
    from app.core.config import get_settings

    config = PriorityConfig.from_settings(get_settings())
    assert config.weights["severity"] == 0.25 and config.weights["waiting_time"] == 0.05
    assert (config.band_critical, config.band_high, config.band_moderate) == (80.0, 60.0, 35.0)
    assert config.waiting_full_hours == 168.0


def test_band_thresholds_must_descend():
    from pydantic import ValidationError

    from tests.test_priority_properties import _make_settings

    with pytest.raises(ValidationError, match="strictly descending"):
        _make_settings(PRIORITY_BAND_HIGH="85")
    with pytest.raises(ValidationError, match="strictly descending"):
        _make_settings(PRIORITY_BAND_MODERATE="60")
