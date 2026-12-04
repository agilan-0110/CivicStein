"""Committed knowledge graph files (Spec 06, task 4.2; Requirements 6.1, 6.2, 6.3, 6.5, 6.6, 6.8).

The excerpt check re-chunks knowledge/documents locally exactly as ingestion does
and needs the cached tokenizer; it is skipped with a reason when the documents
(gitignored, absent in CI) or the tokenizer cache are missing.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.knowledge.excerpts import LocalChunkCache, engineering_edges  # noqa: E402
from app.knowledge.graph import EDGES_FILE, load_knowledge_graph  # noqa: E402
from app.knowledge.sources import knowledge_dir, load_sources  # noqa: E402
from scripts.verify_graph_excerpts import verify_local  # noqa: E402

REPO_KNOWLEDGE = Path(__file__).resolve().parents[2] / "knowledge"
MIN_VERIFIED_EDGES = 30
MAX_EDGES = 60


@pytest.fixture(scope="module")
def graph():
    return load_knowledge_graph(REPO_KNOWLEDGE)


@pytest.fixture(scope="module")
def edges_doc():
    return json.loads((REPO_KNOWLEDGE / EDGES_FILE).read_text(encoding="utf-8"))


def _has_path(paths, start: str, end: str) -> bool:
    return any(p.nodes[0] == start and p.nodes[-1] == end for p in paths)


def test_committed_graph_loads_and_validates(graph, edges_doc):
    # load_knowledge_graph raises GraphValidationError on any schema/reference problem.
    assert graph.status == "ok"
    assert len(graph.edges) == len(edges_doc["edges"]) <= MAX_EDGES
    assert len(graph.nodes) > 0
    managed = [e for e in graph.edges.values() if e.type == "MANAGED_BY"]
    assert {e.evidence.department_code for e in managed} == {
        "roads", "water_supply", "drainage", "electricity", "streetlights"}


def test_backward_paths_from_pothole_reach_water_main_leak(graph):
    paths = graph.backward_paths(["symptom:pothole"], depth=4, max_paths=200)
    assert _has_path(paths, "symptom:pothole", "failure_mechanism:water_main_leak")


def test_forward_paths_from_leak_reach_road_consequence(graph):
    paths = graph.forward_paths(["failure_mechanism:water_main_leak"], depth=4, max_paths=200)
    road = {"symptom:pothole", "symptom:road_depression", "symptom:pavement_cracking", "symptom:sinkhole",
            "asset:road_pavement", "failure_mechanism:loss_of_subgrade_support"}
    assert road & {p.nodes[-1] for p in paths}


def test_electrical_hazard_reachable_from_waterlogging(graph):
    paths = graph.forward_paths(["symptom:waterlogging"], depth=3, max_paths=200)
    assert _has_path(paths, "symptom:waterlogging", "consequence:electrical_shock_hazard")


def test_every_engineering_excerpt_is_verified(edges_doc, capsys):
    settings = get_settings()
    base = knowledge_dir(settings)
    edges = engineering_edges(edges_doc)
    by_id = {s.id: s for s in load_sources(base)}
    cited = sorted({e["evidence"]["source_id"] for e in edges})
    cache = LocalChunkCache(settings, _counter_or_skip(settings), base_dir=base)
    missing = [sid for sid in cited if sid not in by_id or not cache.document_available(by_id[sid])]
    if missing:
        pytest.skip(f"local documents absent (gitignored; not available in CI): {', '.join(missing)}")
    checks = verify_local(edges, settings, cache)
    failed = [(c.edge_id, c.reason) for c in checks if not c.ok]
    verified = len(checks) - len(failed)
    with capsys.disabled():
        print(f"\nverified engineering edges: {verified}/{len(checks)}"
              f" (shortfall below {MIN_VERIFIED_EDGES}: {max(0, MIN_VERIFIED_EDGES - verified)})")
    assert not failed
    assert verified >= MIN_VERIFIED_EDGES


def _counter_or_skip(settings):
    from app.knowledge.tokenizer import get_token_counter

    try:
        return get_token_counter(download=False, settings=settings)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"tokenizer cache unavailable for local re-chunk: {type(exc).__name__}")
