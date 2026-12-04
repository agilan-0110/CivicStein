"""Live Groq reasoning check (Spec 07, opt-in).

Run from backend/ with a GROQ_API_KEY in .env (never printed):

    $env:CIVICSTEIN_LIVE_LLM = "1"; .venv\\Scripts\\python.exe -m pytest tests/test_intelligence_live.py -v -s

One synthetic incident goes through the production reasoning path (curated graph, no retrieval,
so no database is needed) and the configured `GROQ_REASONING_MODEL`. The test passes with a
validated result, or with a recorded `model_unavailable`, and prints only summary counts.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("CIVICSTEIN_LIVE_LLM") != "1",
                                reason="set CIVICSTEIN_LIVE_LLM=1 to call the live Groq model")
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "evaluate_intelligence.py"


def _live_settings():
    """Real settings (.env) captured at import, before the session fixture blanks provider keys for unit tests."""
    if os.environ.get("CIVICSTEIN_LIVE_LLM") != "1":
        return None
    from app.core.config import Settings

    return Settings()


LIVE_SETTINGS = _live_settings()


def _module():
    spec = importlib.util.spec_from_file_location("evaluate_intelligence", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


async def test_live_reasoning_on_one_synthetic_incident():
    from app.core.config import get_settings
    from app.intelligence.providers import AIProviders
    from app.knowledge.graph import get_knowledge_graph

    settings = LIVE_SETTINGS or get_settings()
    if not settings.GROQ_API_KEY.get_secret_value():
        pytest.skip("GROQ_API_KEY is not configured")
    ev = _module()
    import json

    case = json.loads(ev.DATASET.read_text(encoding="utf-8"))["cases"][0]  # leak + road damage
    providers = AIProviders()
    providers.settings = settings  # use the real key, not the blanked unit-test settings
    row = await ev.evaluate_case(case, providers, None, get_knowledge_graph(), settings, False)
    print({k: row.get(k) for k in ("status", "error_code", "raw_hypotheses", "kept_hypotheses", "raw_risks",
                                    "kept_risks", "raw_refs", "removed_refs", "removed_sentences")},
          "model:", settings.GROQ_REASONING_MODEL)

    if row["status"] == "provider_failed":
        assert row["error_code"] == "model_unavailable", f"provider failed: {row['error_code']}"
        return
    assert row["status"] in ("complete", "insufficient_evidence")
    assert row["hypotheses_all_supported"] and row["hypotheses_all_unverified"]
    assert row["risks_capped_and_path_backed"]
    assert row["workflow_fields_in_output"] == []
    assert row["priority_in_bounds"]
