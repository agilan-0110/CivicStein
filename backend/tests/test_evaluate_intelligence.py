"""Fake-mode intelligence evaluation (Spec 07 task 5.1), offline: curated graph, no retrieval, scripted provider."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "evaluate_intelligence.py"
pytestmark = pytest.mark.usefixtures("patched_env")


def _module():
    spec = importlib.util.spec_from_file_location("evaluate_intelligence", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def test_fake_mode_offline_evaluation(tmp_path):
    out = tmp_path / "result.json"
    assert _module().main(["--mode", "fake", "--retrieval", "none", "--output", str(out)]) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    s = result["summary"]
    assert result["mode"] == "fake" and result["synthetic"] is True and s["cases"] == 5
    assert s["expected_nodes_matched"] == 1.0
    assert s["graph_path_correctness"] == 1.0
    assert s["priority_in_bounds"] is True and s["override_outcomes_as_expected"] == 1.0
    assert s["unsupported_claims_removed"] is True
    assert s["all_kept_hypotheses_supported_and_unverified"] is True
    assert s["all_kept_risks_capped_and_path_backed"] is True
    assert s["injection_fenced"] == [True]
    # The scripted provider invents refs on purpose; some must have been removed.
    assert s["citation_validity"] is not None and s["citation_validity"] < 1.0
    by_id = {c["id"]: c for c in result["cases"]}
    assert by_id["I04_unrelated"]["status"] == "insufficient_evidence"
    assert by_id["I02_waterlogging_streetlight"]["priority"]["band"] == "critical"
    assert "deep_water_over_electrical" in by_id["I02_waterlogging_streetlight"]["priority"]["override_codes"]
    assert all(c["workflow_fields_in_output"] == [] for c in result["cases"] if "workflow_fields_in_output" in c)
