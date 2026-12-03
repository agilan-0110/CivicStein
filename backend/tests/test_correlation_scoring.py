"""Unit tests for pure correlation rules and scoring (Spec 05, task 2.1). Synthetic data only."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.intelligence.correlation import rules
from app.intelligence.correlation.scoring import (
    HEURISTIC_NOTE,
    ComplaintSignals,
    ScoringConfig,
    auto_blockers,
    build_categories,
    combine,
    dependency_score,
    haversine_m,
    history_score,
    is_auto_eligible,
    is_proposal_eligible,
    is_recordable,
    meets_incident_quorum,
    score_pair,
    semantic_from_cosine,
    spatial_score,
    temporal_score,
)

CFG = ScoringConfig()
T0 = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
LAT, LON = 13.0827, 80.2707  # synthetic point in Chennai
M_PER_DEG_LAT = 111_195.0


def sig(
    north_m: float | None = 0.0,
    *,
    hours: float = 0.0,
    cats: dict[str, float] | None = None,
    emb: list[float] | None = None,
    acc: float | None = None,
    uncertain: bool = False,
    created: bool = True,
    ai: dict[str, float] | None = None,
) -> ComplaintSignals:
    return ComplaintSignals(
        created_at=T0 + timedelta(hours=hours) if created else None,
        latitude=None if north_m is None else LAT + north_m / M_PER_DEG_LAT,
        longitude=None if north_m is None else LON,
        accuracy_m=acc,
        categories=cats or {},
        uncertain=uncertain,
        embedding=emb,
        ai_categories=ai or {},
    )


def ai_sig(north_m: float | None = 0.0, *, ai: dict[str, float], **kw) -> ComplaintSignals:
    """Signals whose categories come from the AI classification (as the engine builds them)."""
    return sig(north_m, cats=dict(ai), ai=ai, **kw)


# ---------------------------- rules ---------------------------- #


def test_rules_version_relation_and_symmetry():
    assert rules.RULES_VERSION == "2026.12-r1"
    assert all(r.relation == "MAY_RELATE_TO" for r in rules.RULES)
    for a in rules.DOMAINS:
        assert rules.rule_strength(a, a) == 1.0
        for b in rules.DOMAINS:
            assert rules.rule_strength(a, b) == rules.rule_strength(b, a)
    expected = {
        ("water_supply", "roads"): 0.7, ("water_supply", "drainage"): 0.6,
        ("drainage", "roads"): 0.6, ("drainage", "electricity"): 0.5,
        ("drainage", "streetlights"): 0.4, ("water_supply", "electricity"): 0.3,
        ("roads", "streetlights"): 0.2,
    }
    for (a, b), s in expected.items():
        assert rules.rule_strength(b, a) == s
    assert rules.rule_strength("roads", "electricity") == 0.0
    assert rules.get_rule("streetlights", "water_supply") is None


def test_graph_export_shape():
    graph = rules.as_graph_edges()
    assert graph["version"] == rules.RULES_VERSION
    node_ids = {n["id"] for n in graph["nodes"]}
    assert node_ids == {f"domain:{d}" for d in rules.DOMAINS}
    edges = graph["edges"]
    # 5 self-loops + 7 symmetric rules exported in both directions.
    assert len(edges) == 5 + 7 * 2
    for e in edges:
        assert {"source", "target", "relation", "strength", "version"} <= e.keys()
        assert e["source"] in node_ids and e["target"] in node_ids
        assert e["relation"] == "MAY_RELATE_TO" and e["candidate_only"] is True
    pairs = {(e["source"], e["target"]) for e in edges}
    assert ("domain:roads", "domain:water_supply") in pairs
    assert ("domain:water_supply", "domain:roads") in pairs


def test_keyword_categories_english_and_tamil():
    assert rules.keyword_categories("Water pipe leaking near the potholes") == {
        "water_supply": 0.5, "roads": 0.5,
    }
    assert rules.keyword_categories("குடிநீர் குழாய் கசிவு, சாலையில் பள்ளம்") == {
        "water_supply": 0.5, "roads": 0.5,
    }
    assert rules.keyword_categories("தெருவிளக்கு எரியவில்லை") == {"streetlights": 0.5}
    assert rules.keyword_categories("கழிவுநீர் தேங்கி நிற்கிறது") == {"drainage": 0.5}
    assert rules.keyword_categories("") == {}
    assert rules.keyword_categories("nothing relevant here") == {}


def test_build_categories_filters_low_confidence_and_merges_keywords():
    cats = build_categories(
        [{"domain": "roads", "confidence": 0.9}, {"domain": "electricity", "confidence": 0.29}],
        "leak from the pipe",
    )
    assert cats == {"roads": 0.9, "water_supply": 0.5}


# --------------------------- components --------------------------- #


def test_haversine_known_distance():
    assert haversine_m(LAT, LON, LAT + 100 / M_PER_DEG_LAT, LON) == pytest.approx(100, abs=0.5)


def test_spatial_score_with_accuracy_slack_and_radius():
    assert spatial_score(sig(0), sig(0), CFG).value == 1.0
    assert spatial_score(sig(0), sig(50), CFG).value == pytest.approx(0.5, abs=0.01)
    # 10 + 20 m accuracy reduces 50 m to an effective 20 m.
    assert spatial_score(sig(0, acc=10), sig(50, acc=20), CFG).value == pytest.approx(0.8, abs=0.01)
    # Slack is capped at R/2.
    assert spatial_score(sig(0, acc=500), sig(90, acc=500), CFG).value == pytest.approx(0.6, abs=0.01)
    assert spatial_score(sig(0), sig(150), CFG).value == 0.0
    missing = spatial_score(sig(None), sig(0), CFG)
    assert missing.missing and missing.value is None


def test_dependency_score_formula_and_missing():
    same = dependency_score(sig(cats={"roads": 0.9}), sig(cats={"roads": 0.4}), CFG)
    assert same.value == pytest.approx(0.5)  # 1.0 * min(1, 0.4/0.8)
    cross = dependency_score(sig(cats={"water_supply": 0.8}), sig(cats={"roads": 0.8}), CFG)
    assert cross.value == pytest.approx(0.7)
    assert cross.evidence["best_domains"] == ["water_supply", "roads"]
    none = dependency_score(sig(cats={"roads": 0.9}), sig(cats={"electricity": 0.9}), CFG)
    assert none.value == 0.0 and not none.missing
    missing = dependency_score(sig(cats={}), sig(cats={"roads": 0.9}), CFG)
    assert missing.missing and missing.value is None


def test_semantic_mapping_and_missing():
    assert semantic_from_cosine(0.2) == 0.0
    assert semantic_from_cosine(0.5) == pytest.approx(0.5)
    assert semantic_from_cosine(0.8) == 1.0
    assert semantic_from_cosine(-1.0) == 0.0
    b = score_pair(sig(emb=[1.0, 0.0]), sig(emb=None))
    assert "semantic" in b.missing and b.value("semantic") is None


def test_temporal_score_and_window():
    assert temporal_score(sig(), sig(hours=168), CFG).value == pytest.approx(0.5)
    assert temporal_score(sig(), sig(hours=-168), CFG).value == pytest.approx(0.5)
    assert temporal_score(sig(), sig(hours=400), CFG).value == 0.0
    assert temporal_score(sig(created=False), sig(), CFG).missing


def test_history_score_missing_is_not_negative():
    assert history_score(None, CFG).missing
    assert history_score(0, CFG).missing
    assert history_score(1, CFG).value == pytest.approx(1 / 3)
    assert history_score(5, CFG).value == 1.0


# ------------------------- total and weights ------------------------- #


def test_total_keeps_core_weights_and_drops_missing_history():
    a = sig(0, cats={"roads": 0.8}, emb=[1.0, 0.0])
    b = sig(0, cats={"roads": 0.8}, emb=[1.0, 0.0])
    full = score_pair(a, b)
    # All core signals are 1.0; history missing -> excluded from denominator.
    assert full.total == pytest.approx(1.0)
    assert full.missing == ["history"]
    no_emb = score_pair(sig(0, cats={"roads": 0.8}), b)
    # Semantic missing keeps its 0.25 weight: 0.70 / 0.95.
    assert no_emb.total == pytest.approx(0.70 / 0.95)
    with_hist = score_pair(a, b, prior_incidents=3)
    assert with_hist.total == pytest.approx(1.0)
    weak_hist = score_pair(a, b, prior_incidents=1)
    assert weak_hist.total == pytest.approx((0.95 + 0.05 / 3) / 1.0)


def test_weights_are_configurable():
    cfg = ScoringConfig(w_spatial=1.0, w_dependency=0.0, w_semantic=0.0, w_temporal=0.0)
    b = score_pair(sig(0), sig(50), config=cfg)
    assert b.total == pytest.approx(0.5, abs=0.01)


def test_config_reads_settings_names():
    settings = SimpleNamespace(
        CORRELATION_RADIUS_M=200.0, CORRELATION_WINDOW_HOURS=48.0,
        CORRELATION_W_SPATIAL=0.3, CORRELATION_W_DEPENDENCY=0.3, CORRELATION_W_SEMANTIC=0.25,
        CORRELATION_W_TEMPORAL=0.1, CORRELATION_W_HISTORY=0.05,
        CORRELATION_RECORD_THRESHOLD=0.3, CORRELATION_PROPOSAL_THRESHOLD=0.55,
        CORRELATION_MIN_DEPENDENCY=0.4, CORRELATION_AUTO_THRESHOLD=0.8,
        CORRELATION_AUTO_MIN_CATEGORY_CONFIDENCE=0.75, CORRELATION_AUTO_MIN_CATEGORY_MARGIN=0.25,
    )
    cfg = ScoringConfig.from_settings(settings)
    assert cfg.radius_m == 200.0 and cfg.window_hours == 48.0
    assert cfg.auto_min_category_confidence == 0.75 and cfg.auto_min_category_margin == 0.25
    defaults = ScoringConfig()
    assert (defaults.auto_min_category_confidence, defaults.auto_min_category_margin) == (0.70, 0.20)


def test_breakdown_is_explainable_and_serializable():
    b = score_pair(sig(0, cats={"roads": 0.8}), sig(30, cats={"roads": 0.8}))
    assert b.note == HEURISTIC_NOTE and "not probabilities" in b.note
    assert b.engine_version and b.rules_version == "2026.12-r1"
    dumped = b.model_dump(mode="json")
    assert set(dumped["components"]) == {"spatial", "dependency", "semantic", "temporal", "history"}
    for comp in dumped["components"].values():
        assert comp["explanation"] and "weight" in comp
    assert combine(b.components, CFG) == b.total


# ----------------------------- thresholds ----------------------------- #


def test_proximity_only_is_never_proposed():
    b = score_pair(sig(0, cats={"roads": 0.9}, emb=[1, 0]), sig(0, cats={"electricity": 0.9}, emb=[1, 0]))
    assert b.value("dependency") == 0.0
    assert not is_proposal_eligible(b)
    b2 = score_pair(sig(0, emb=[1, 0]), sig(0, emb=[1, 0]))
    assert "dependency" in b2.missing and not is_proposal_eligible(b2)


def test_text_only_is_never_proposed():
    far = score_pair(sig(0, cats={"roads": 0.9}, emb=[1, 0]), sig(500, cats={"roads": 0.9}, emb=[1, 0]))
    assert not far.within_radius and not is_proposal_eligible(far)
    no_coords = score_pair(sig(None, cats={"roads": 0.9}, emb=[1, 0]), sig(0, cats={"roads": 0.9}, emb=[1, 0]))
    assert "spatial" in no_coords.missing and not is_proposal_eligible(no_coords)


def test_outside_window_is_never_proposed():
    b = score_pair(sig(0, cats={"roads": 0.9}, emb=[1, 0]),
                   sig(0, hours=400, cats={"roads": 0.9}, emb=[1, 0]))
    assert not b.within_window and not is_proposal_eligible(b)


def test_same_category_strong_pair_auto_approves():
    b = score_pair(ai_sig(0, ai={"roads": 0.9}, emb=[1, 0]),
                   ai_sig(20, hours=24, ai={"roads": 0.9}, emb=[1, 0.05]))
    assert is_recordable(b) and is_proposal_eligible(b) and is_auto_eligible(b)
    assert auto_blockers(b) == []
    assert not is_auto_eligible(b, new_has_active_membership=True)
    assert auto_blockers(b, new_has_active_membership=True) == ["new_complaint_already_grouped"]


def test_demo_shared_secondary_category_is_proposed_not_auto():
    # Live-demo regression: road damage (Roads .95 / Drainage .60) and waterlogging
    # (Drainage .90 / Roads .30) shared Drainage, which is not the road report's top category.
    road = ai_sig(0, ai={"roads": 0.95, "drainage": 0.60}, emb=[1, 0])
    water = ai_sig(15, hours=2, ai={"drainage": 0.90, "roads": 0.30}, emb=[1, 0.05])
    b = score_pair(road, water)
    assert b.best_domains == ("drainage", "drainage") and not b.cross_category
    assert b.total >= CFG.auto_threshold  # the old rule would have auto-grouped
    assert is_proposal_eligible(b) and not is_auto_eligible(b)
    assert auto_blockers(b) == ["new_shared_category_not_top_ai_category"]
    # Same result with the roles swapped.
    assert auto_blockers(score_pair(water, road)) == ["related_shared_category_not_top_ai_category"]


def test_keyword_only_category_never_auto_approves():
    a = sig(0, cats={"roads": 0.9}, emb=[1, 0])  # no AI classification candidates
    b = ai_sig(10, hours=1, ai={"roads": 0.9}, emb=[1, 0])
    br = score_pair(a, b)
    assert is_proposal_eligible(br) and not is_auto_eligible(br)
    assert "new_category_keyword_only" in auto_blockers(br)


@pytest.mark.parametrize(
    ("ai", "blocker"),
    [
        ({"roads": 0.65}, "new_category_confidence_below_minimum"),
        ({"roads": 0.80, "drainage": 0.65}, "new_category_margin_below_minimum"),
        ({"roads": 0.80, "drainage": 0.80}, "new_category_margin_below_minimum"),
    ],
)
def test_ambiguous_or_low_confidence_classification_never_auto_approves(ai, blocker):
    b = score_pair(ai_sig(0, ai=ai, emb=[1, 0]), ai_sig(10, hours=1, ai={"roads": 0.9}, emb=[1, 0]))
    assert not is_auto_eligible(b)
    assert blocker in auto_blockers(b)


def test_category_gate_boundaries_and_single_candidate_margin():
    # Exactly at the minimum confidence; a single candidate's margin is its confidence.
    b = score_pair(ai_sig(0, ai={"roads": 0.7}, emb=[1, 0]), ai_sig(10, hours=1, ai={"roads": 0.9}, emb=[1, 0]))
    assert b.category_new.ai_margin == pytest.approx(0.7)
    assert is_auto_eligible(b)
    # Margin of 0.25 >= 0.2 passes.
    b2 = score_pair(ai_sig(0, ai={"roads": 0.9, "drainage": 0.65}, emb=[1, 0]),
                    ai_sig(10, hours=1, ai={"roads": 0.9}, emb=[1, 0]))
    assert b2.best_domains == ("roads", "roads") and is_auto_eligible(b2)


@pytest.mark.parametrize(
    ("kw", "blocker"),
    [
        ({"emb": None}, "semantic_missing"),
        ({"emb": [0.5, 0.866]}, "semantic_below_auto_threshold"),  # cosine 0.5 -> semantic 0.5
        ({"hours": 200}, "temporal_below_auto_threshold"),
        ({"north_m": 50}, "spatial_below_auto_threshold"),
    ],
)
def test_weak_or_missing_independent_evidence_never_auto_approves(kw, blocker):
    base = {"north_m": 5, "hours": 1, "emb": [1, 0]}
    base.update(kw)
    north = base.pop("north_m")
    b = score_pair(ai_sig(0, ai={"roads": 0.9}, emb=[1, 0]), ai_sig(north, ai={"roads": 0.9}, **base))
    assert not is_auto_eligible(b)
    assert blocker in auto_blockers(b)


def test_missing_semantic_is_proposal_only_with_independent_signals():
    a = ai_sig(0, ai={"roads": 0.9})
    b = ai_sig(10, hours=1, ai={"roads": 0.9})
    br = score_pair(a, b)
    assert "semantic" in br.missing
    assert is_proposal_eligible(br) and not is_auto_eligible(br)
    assert "semantic_missing" in auto_blockers(br)
    # Without semantic, missing temporal fails the proposal criteria.
    no_time = score_pair(ai_sig(0, ai={"roads": 0.9}, created=False), b)
    assert not is_proposal_eligible(no_time)
    # Without semantic, temporal at exactly the window edge (score 0) is not enough.
    edge = score_pair(a, ai_sig(0, hours=CFG.window_hours, ai={"roads": 0.9}))
    assert edge.within_window and edge.value("temporal") == 0.0
    assert not is_proposal_eligible(edge)
    # Without semantic, a weak dependency is not compensated by proximity.
    weak = score_pair(ai_sig(0, ai={"roads": 0.9}), ai_sig(0, hours=1, ai={"streetlights": 0.9}))
    assert not is_proposal_eligible(weak)


def test_uncertain_category_never_auto_approves():
    b = score_pair(sig(0, cats={"roads": 0.9}, emb=[1, 0], uncertain=True),
                   sig(0, cats={"roads": 0.9}, emb=[1, 0]))
    assert is_proposal_eligible(b) and not is_auto_eligible(b)


def test_cross_category_proposes_but_never_auto_approves():
    b = score_pair(sig(0, cats={"water_supply": 0.9}, emb=[1, 0]),
                   sig(10, cats={"roads": 0.9}, emb=[1, 0]))
    assert b.cross_category and b.best_domains == ("water_supply", "roads")
    assert b.total >= 0.80
    assert is_proposal_eligible(b)
    assert not is_auto_eligible(b)


def test_low_dependency_below_minimum_is_not_proposed():
    b = score_pair(sig(0, cats={"roads": 0.9}, emb=[1, 0]),
                   sig(0, cats={"streetlights": 0.9}, emb=[1, 0]))
    assert b.value("dependency") == pytest.approx(0.2)
    assert not is_proposal_eligible(b)


def test_tamil_keyword_pair_scores_through_categories():
    a = sig(0, cats=build_categories(None, "குடிநீர் குழாய் கசிவு"))
    b = sig(15, cats=build_categories(None, "சாலையில் பெரிய பள்ளம்"))
    br = score_pair(a, b)
    # Keyword confidence 0.5 -> 0.625 after saturation; 0.7 * 0.625.
    assert br.value("dependency") == pytest.approx(0.4375)
    assert br.cross_category


def test_incident_quorum_chaining_guard():
    assert meets_incident_quorum(1, 2)
    assert not meets_incident_quorum(1, 3)
    assert meets_incident_quorum(2, 3)
    assert not meets_incident_quorum(0, 0)
