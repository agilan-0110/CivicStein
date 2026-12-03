"""Correlation evaluation script (Spec 05, Requirement 8). Fake embedder; no model, DB or network.

These tests check that metrics are computed from real scoring runs. They do not
assert that any accuracy target is met.
"""

from __future__ import annotations

import json

import pytest

from app.intelligence.embeddings import FakeEmbedder, normalize_text
from scripts import evaluate_correlation as ev


@pytest.fixture(scope="module")
def dataset():
    return ev.load_dataset()


def _in_unit(value):
    return value is None or 0.0 <= value <= 1.0


def test_dataset_is_synthetic_and_covers_required_cases(dataset):
    assert dataset["synthetic"] is True
    assert "not represent real-world accuracy" in dataset["disclaimer"]
    slices = {s for p in dataset["pairs"] for s in p["slices"]}
    for required in ("same_category", "cross_category", "proximity_only", "text_only", "out_of_window",
                     "low_dependency_rule", "tamil", "missing_coords", "missing_embedding",
                     "duplicate_evidence", "ambiguous"):
        assert required in slices
    labels = [p["related"] for p in dataset["pairs"]]
    assert 60 <= len(labels) <= 100 and any(labels) and not all(labels)
    ids = {c["id"] for c in dataset["complaints"]}
    assert all(p["a"] in ids and p["b"] in ids for p in dataset["pairs"])


def test_tamil_text_uses_english_transcript_or_is_missing(dataset):
    by_id = {c["id"]: c for c in dataset["complaints"]}
    tamil = [c for c in by_id.values() if c["description_language"] == "ta"]
    assert tamil
    for item in tamil:
        text = ev.embedding_text(item)
        if item["english_text"]:
            assert text == normalize_text(item["english_text"])
            assert not any("\u0B80" <= ch <= "\u0BFF" for ch in text)
        else:
            assert text is None


def test_evaluate_with_fake_embedder_reports_bounded_metrics(dataset):
    report = ev.evaluate(dataset, FakeEmbedder())
    assert report["disclaimer"] == ev.DISCLAIMER
    assert report["dataset"]["pairs"] == len(dataset["pairs"])
    for system in (report["engine"], report["baseline_semantic"], report["baseline_semantic_sweep"]["best"]):
        for key in ("precision", "recall", "f1"):
            assert _in_unit(system[key])
    cm = report["engine"]["confusion"]
    assert sum(cm.values()) == len(dataset["pairs"])
    assert cm["tp"] + cm["fn"] == report["dataset"]["related"]
    for s in report["slices"].values():
        assert _in_unit(s["engine"]["precision"]) and _in_unit(s["engine"]["recall"])
    # Engine predictions come from scoring rules: no prediction without spatial and dependency evidence.
    for row in report["pairs"]:
        assert _in_unit(row["total"])
        if row["engine_pred"]:
            assert row["components"]["spatial"] and row["components"]["dependency"]
    assert report["auto_eligible"]["cross_category_among_them"] == 0


def test_evaluation_is_deterministic(dataset):
    first = ev.evaluate(dataset, FakeEmbedder())
    second = ev.evaluate(dataset, FakeEmbedder())
    first.pop("generated_at"), second.pop("generated_at")
    assert first == second


def test_metrics_handles_no_predictions():
    m = ev.metrics([True, False], [False, False])
    assert m["precision"] is None and m["recall"] == 0.0 and m["f1"] == 0.0


def test_main_writes_results_file(tmp_path, capsys):
    out = tmp_path / "result.json"
    assert ev.main(["--embedder", "fake", "--out", str(out)]) == 0
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["embedder"]["model"] == "fake-hash-384"
    assert written["engine_version"] and written["rules_version"]
    assert "SYNTHETIC results; not real-world accuracy." in capsys.readouterr().out
