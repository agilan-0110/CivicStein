"""Spec 06 task 4.1: knowledge graph loader, validation, traversal and matching.

All graphs here are synthetic and built in-test. They are not engineering facts.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import networkx as nx
import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from app.intelligence.embeddings import normalize_text
from app.knowledge import graph as kg_mod
from app.knowledge.graph import (
    CAUSAL_EDGE_TYPES,
    GraphValidationError,
    build_knowledge_graph,
    load_knowledge_graph,
)

SRC = "cpheeo-2005-om-water-supply"
SOURCES = frozenset({SRC, "ndma-urban-flooding-2010"})
CHUNK = "kc_" + "a" * 32
REVERSED = {"MAY_INDICATE", "DEPENDS_ON"}


def node(node_id: str, label: str | None = None, aliases=(), domains=()) -> dict:
    return {
        "id": node_id,
        "type": node_id.split(":", 1)[0],
        "label": label or node_id.split(":", 1)[1].replace("-", " "),
        "aliases": list(aliases),
        "domains": list(domains),
        "description": "synthetic test node",
    }


def eng_edge(edge_id: str, etype: str, s: str, t: str, status: str = "source_supported") -> dict:
    return {
        "id": edge_id,
        "type": etype,
        "source": s,
        "target": t,
        "conditions": ["synthetic condition"],
        "explanation": "synthetic explanation",
        "verification_status": status,
        "evidence": {
            "source_id": SRC,
            "chunk_id": CHUNK,
            "page_start": 3,
            "page_end": 4,
            "section": "4.2 Leakage",
            "excerpt": "synthetic excerpt",
        },
    }


def dept_edge(edge_id: str, s: str, t: str, code: str = "water_supply") -> dict:
    return {
        "id": edge_id,
        "type": "MANAGED_BY",
        "source": s,
        "target": t,
        "conditions": [],
        "explanation": "department ownership",
        "verification_status": "source_supported",
        "evidence": {"kind": "department_seed", "department_code": code},
    }


def docs(nodes: list[dict], edges: list[dict]) -> tuple[dict, dict]:
    return {"schema_version": "1", "nodes": nodes}, {"schema_version": "1", "edges": edges}


def base_docs() -> tuple[dict, dict]:
    nodes = [
        node("asset:water-main", aliases=["pipeline"], domains=["water_supply"]),
        node("symptom:water-leak", aliases=["leak", "கசிவு"], domains=["water_supply"]),
        node("symptom:pothole", aliases=["பள்ளம்"], domains=["roads"]),
        node("failure_mechanism:joint-failure"),
        node("consequence:road-damage", domains=["roads"]),
        node("department:water-supply"),
        node("inspection_action:leak-survey"),
    ]
    edges = [
        eng_edge("e-001", "MAY_INDICATE", "symptom:water-leak", "failure_mechanism:joint-failure"),
        eng_edge("e-002", "MAY_CAUSE", "failure_mechanism:joint-failure", "consequence:road-damage",
                 "curated_conditional"),
        dept_edge("e-003", "asset:water-main", "department:water-supply"),
        eng_edge("e-004", "REQUIRES", "failure_mechanism:joint-failure", "inspection_action:leak-survey"),
        eng_edge("e-005", "MAY_CAUSE", "failure_mechanism:joint-failure", "symptom:water-leak", "unverified"),
        eng_edge("e-006", "DEPENDS_ON", "consequence:road-damage", "asset:water-main"),
    ]
    return docs(nodes, edges)


def build(nodes_doc, edges_doc):
    return build_knowledge_graph(nodes_doc, edges_doc, source_ids=SOURCES)


# ------------------------------------------------------------------ #
# Unit tests
# ------------------------------------------------------------------ #

def test_valid_graph_builds_with_version():
    g = build(*base_docs())
    assert g.status == "ok"
    assert len(g.nodes) == 7 and len(g.edges) == 6
    assert g.graph_version == f"1:{g.checksum[:16]}"
    assert len(g.checksum) == 64


def test_causal_orientation_and_parallel_edges_merge():
    g = build(*base_docs())
    fwd = g.forward_paths(["failure_mechanism:joint-failure"], 1)
    by_nodes = {p.nodes: p for p in fwd}
    # MAY_INDICATE symptom->mechanism is oriented mechanism->symptom, merged with parallel MAY_CAUSE.
    leak = by_nodes[("failure_mechanism:joint-failure", "symptom:water-leak")]
    assert [e.id for e in leak.steps[0].edges] == ["e-001", "e-005"]
    assert leak.weakest_status == "source_supported"  # a step is as strong as its best edge
    assert ("failure_mechanism:joint-failure", "consequence:road-damage") in by_nodes
    # REQUIRES, MANAGED_BY are non-causal.
    assert all("inspection_action:leak-survey" not in p.nodes for p in fwd)
    # DEPENDS_ON consequence->asset is oriented asset->consequence.
    assert [p.nodes for p in g.forward_paths(["asset:water-main"], 1)] == [
        ("asset:water-main", "consequence:road-damage")
    ]
    back = g.backward_paths(["symptom:water-leak"], 1)
    assert [p.nodes for p in back] == [("symptom:water-leak", "failure_mechanism:joint-failure")]
    step_edge = back[0].steps[0].edges[0]
    assert (step_edge.source_id, step_edge.chunk_id, step_edge.page_start, step_edge.excerpt) == (
        SRC, CHUNK, 3, "synthetic excerpt"
    )


def test_traversal_depth_bounds_and_unknown_ids():
    g = build(*base_docs())
    for bad in (0, 6, True, 2.0):
        with pytest.raises(ValueError):
            g.forward_paths(["symptom:water-leak"], bad)
    paths = g.backward_paths(["symptom:water-leak", "symptom:ghost"])
    assert paths.unknown_ids == ("symptom:ghost",)
    assert all(len(p.steps) <= 3 for p in paths)


def test_subgraph_includes_non_causal_edges():
    g = build(*base_docs())
    view = g.subgraph(["failure_mechanism:joint-failure", "asset:water-main", "nope:x"])
    ids = {e.id for e in view.edges}
    assert {"e-003", "e-004"} <= ids
    assert "department:water-supply" in {n.id for n in view.nodes}
    assert view.unknown_ids == ("nope:x",)


def test_match_nodes_english_tamil_and_domain_boost():
    g = build(*base_docs())
    m = g.match_nodes("Big LEAK near the pipeline today", ["water_supply"])
    ids = [x.node_id for x in m]
    assert set(ids) == {"symptom:water-leak", "asset:water-main"}
    leak = next(x for x in m if x.node_id == "symptom:water-leak")
    assert leak.matched_terms == ("leak",)
    assert g.match_nodes("சாலையில் பள்ளம் உள்ளது")[0].node_id == "symptom:pothole"
    # Word-start matching: "bleak" must not match "leak"; only symptom/asset nodes match.
    assert g.match_nodes("bleak joint failure") == []
    boosted = g.match_nodes("leak", ["water_supply"])[0].score
    assert boosted == pytest.approx(g.match_nodes("leak")[0].score + 0.1)
    assert g.match_nodes("   ") == []


def test_background_rules_are_candidate_only_and_separate():
    g = build(*base_docs())
    rules = g.background_rules
    assert rules["candidate_only"] is True
    assert rules["edges"] and all(e["candidate_only"] is True for e in rules["edges"])
    domain_nodes = {n["id"] for n in rules["nodes"]}
    assert not domain_nodes & set(g.nodes)
    for p in g.forward_paths(list(g.nodes), 3, max_paths=1000):
        assert not set(p.nodes) & domain_nodes


def test_validation_lists_every_problem_and_limits():
    nodes_doc, edges_doc = base_docs()
    edges_doc["edges"][0]["evidence"]["excerpt"] = "x" * 301
    edges_doc["edges"][1]["evidence"]["page_start"] = None
    edges_doc["edges"][1]["evidence"]["section"] = None
    edges_doc["edges"].append(dept_edge("e-007", "asset:water-main", "department:water-supply", "parks"))
    nodes_doc["schema_version"] = "2"
    with pytest.raises(GraphValidationError) as exc:
        build(nodes_doc, edges_doc)
    assert {"invalid_excerpt", "missing_reference", "unknown_department_code", "schema_version"} <= exc.value.codes

    nodes_doc, edges_doc = base_docs()
    template = edges_doc["edges"][1]
    edges_doc["edges"] = [dict(template, id=f"e-{i:03d}") for i in range(1, 62)]
    with pytest.raises(GraphValidationError) as exc:
        build(nodes_doc, edges_doc)
    assert exc.value.codes == {"too_many_edges"}


def _write(directory: Path, nodes_doc=None, edges_doc=None, sources=True) -> None:
    (directory / "graph").mkdir(parents=True, exist_ok=True)
    if sources:
        (directory / "sources.json").write_text(
            # Synthetic sources marked redistributable so synthetic verbatim excerpts are allowed.
            json.dumps({"metadata": {}, "sources": [{"id": s, "github_redistributable": True} for s in sorted(SOURCES)]}),
            encoding="utf-8"
        )
    if nodes_doc is not None:
        (directory / "graph" / "nodes.json").write_text(json.dumps(nodes_doc), encoding="utf-8")
    if edges_doc is not None:
        (directory / "graph" / "edges.json").write_text(json.dumps(edges_doc), encoding="utf-8")


def test_load_files_missing_partial_and_valid(tmp_path):
    _write(tmp_path)
    empty = load_knowledge_graph(tmp_path)
    assert empty.status == "empty" and not empty.nodes
    assert empty.missing_files == ("graph/nodes.json", "graph/edges.json")
    assert empty.forward_paths(["symptom:x"]) == [] and empty.match_nodes("leak") == []

    nodes_doc, edges_doc = base_docs()
    _write(tmp_path, nodes_doc=nodes_doc)
    with pytest.raises(GraphValidationError) as exc:
        load_knowledge_graph(tmp_path)
    assert exc.value.codes == {"missing_file"}

    _write(tmp_path, nodes_doc=nodes_doc, edges_doc=edges_doc)
    assert load_knowledge_graph(tmp_path).graph_version == build(nodes_doc, edges_doc).graph_version

    (tmp_path / "sources.json").unlink()  # every cited Source becomes unknown
    with pytest.raises(GraphValidationError) as exc:
        load_knowledge_graph(tmp_path)
    assert "unknown_source_id" in exc.value.codes


def test_restricted_sources_need_a_summary_instead_of_a_quotation():
    nodes_doc, edges_doc = base_docs()
    with pytest.raises(GraphValidationError) as exc:
        build_knowledge_graph(nodes_doc, edges_doc, source_ids=SOURCES, restricted_sources={SRC})
    assert "restricted_excerpt" in exc.value.codes
    for edge in edges_doc["edges"]:
        ev = edge.get("evidence") or {}
        if ev.get("source_id") == SRC:
            ev["summary"] = "Independently worded synthetic summary."
            ev.pop("excerpt")
    graph = build_knowledge_graph(nodes_doc, edges_doc, source_ids=SOURCES, restricted_sources={SRC})
    summarized = [e for e in graph.edges.values() if e.evidence is not None and getattr(e.evidence, "summary", None)]
    assert summarized and all(e.evidence.excerpt is None for e in summarized)
    both = edges_doc["edges"][0]["evidence"]
    both["excerpt"] = "quoted"
    with pytest.raises(GraphValidationError) as exc:
        build_knowledge_graph(nodes_doc, edges_doc, source_ids=SOURCES)
    assert "invalid_excerpt" in exc.value.codes  # exactly one of excerpt or summary


def test_cache_only_successful_loads_and_reload(tmp_path, monkeypatch):
    monkeypatch.setattr(kg_mod, "knowledge_dir", lambda: tmp_path)
    monkeypatch.setattr(kg_mod, "_cache", None)
    _write(tmp_path)
    assert kg_mod.get_knowledge_graph().status == "empty"
    nodes_doc, edges_doc = base_docs()
    _write(tmp_path, nodes_doc=nodes_doc, edges_doc=edges_doc)
    first = kg_mod.get_knowledge_graph()  # empty graph was not cached
    assert first.status == "ok"
    assert kg_mod.get_knowledge_graph() is first
    edges_doc["edges"].pop()
    _write(tmp_path, nodes_doc=nodes_doc, edges_doc=edges_doc)
    assert kg_mod.get_knowledge_graph() is first
    reloaded = kg_mod.reload_knowledge_graph()
    assert reloaded is not first and reloaded.graph_version != first.graph_version
    monkeypatch.setattr(kg_mod, "_cache", None)


def test_repository_graph_files_load_or_are_absent():
    g = load_knowledge_graph()  # real knowledge/ folder; files are authored in task 4.2
    assert g.status in {"ok", "empty"}


# ------------------------------------------------------------------ #
# Property tests
# ------------------------------------------------------------------ #

DEFECTS = {
    "duplicate_node": "duplicate_node_id",
    "duplicate_edge": "duplicate_edge_id",
    "unknown_ref": "unknown_node_ref",
    "unknown_node_type": "unknown_node_type",
    "unknown_edge_type": "unknown_edge_type",
    "unknown_source": "unknown_source_id",
    "missing_evidence": "missing_evidence",
    "unknown_department": "unknown_department_code",
}


def _apply_defect(nodes_doc: dict, edges_doc: dict, defect: str, data) -> None:
    nodes, edges = nodes_doc["nodes"], edges_doc["edges"]
    eng = [e for e in edges if e["type"] != "MANAGED_BY"]
    if defect == "duplicate_node":
        nodes.append(copy.deepcopy(data.draw(st.sampled_from(nodes))))
    elif defect == "duplicate_edge":
        edges.append(copy.deepcopy(data.draw(st.sampled_from(edges))))
    elif defect == "unknown_ref":
        edge = data.draw(st.sampled_from(edges))
        edge[data.draw(st.sampled_from(["source", "target"]))] = "symptom:ghost-" + data.draw(
            st.text("abcxyz", min_size=1, max_size=6))
    elif defect == "unknown_node_type":
        data.draw(st.sampled_from(nodes))["type"] = data.draw(st.sampled_from(["domain", "risk", "", "Asset"]))
    elif defect == "unknown_edge_type":
        data.draw(st.sampled_from(edges))["type"] = data.draw(st.sampled_from(["CAUSES", "may_cause", "RELATED"]))
    elif defect == "unknown_source":
        data.draw(st.sampled_from(eng))["evidence"]["source_id"] = data.draw(
            st.text(min_size=1, max_size=20).filter(lambda s: s not in SOURCES))
    elif defect == "missing_evidence":
        edge = data.draw(st.sampled_from(eng))
        if data.draw(st.booleans()):
            del edge["evidence"]
        else:
            edge["evidence"] = None
    elif defect == "unknown_department":
        edges.append(dept_edge("e-099", "asset:water-main", "department:water-supply", data.draw(
            st.text("abcdefghij_", min_size=1, max_size=12).filter(lambda s: s not in kg_mod.DEPARTMENT_CODES))))


# Feature: 06-knowledge-rag-graph, Property 8: Graph validation rejects invalid graphs
@settings(max_examples=100, deadline=None)
@given(defect=st.sampled_from(sorted(DEFECTS)), data=st.data())
def test_property_8_validation_rejects_invalid_graphs(defect, data):
    """**Validates: Requirements 6.2, 6.3, 6.4**"""
    nodes_doc, edges_doc = base_docs()
    build(nodes_doc, edges_doc)  # the unmutated graph is valid
    _apply_defect(nodes_doc, edges_doc, defect, data)
    with pytest.raises(GraphValidationError) as exc:
        build(nodes_doc, edges_doc)
    assert DEFECTS[defect] in exc.value.codes
    assert any(p.code == DEFECTS[defect] and p.message for p in exc.value.problems)


STATUSES = ["source_supported", "curated_conditional", "unverified"]
CAUSAL = sorted(CAUSAL_EDGE_TYPES)


@st.composite
def random_graph(draw, max_nodes: int = 7, max_edges: int = 14):
    n = draw(st.integers(1, max_nodes))
    ids = [f"failure_mechanism:n{i}" for i in range(n)]
    nodes = [node(i) for i in ids]
    raw = draw(st.lists(
        st.tuples(st.integers(0, n - 1), st.integers(0, n - 1), st.sampled_from(CAUSAL + ["REQUIRES", "MITIGATES"]),
                  st.sampled_from(STATUSES)),
        max_size=max_edges,
    ))  # self-loops, cycles and parallel edges are allowed
    edges = [eng_edge(f"e-{k + 1:03d}", t, ids[a], ids[b], s) for k, (a, b, t, s) in enumerate(raw)]
    return docs(nodes, edges)


def _oriented(edge) -> tuple[str, str]:
    return (edge.target, edge.source) if edge.type in REVERSED else (edge.source, edge.target)


def _brute_force(nodes_doc, edges_doc, starts, depth) -> set[tuple[str, ...]]:
    g = nx.DiGraph()
    g.add_nodes_from(n["id"] for n in nodes_doc["nodes"])
    for e in edges_doc["edges"]:
        if e["type"] in CAUSAL_EDGE_TYPES:
            u, v = (e["target"], e["source"]) if e["type"] in REVERSED else (e["source"], e["target"])
            if u != v:
                g.add_edge(u, v)
    out: set[tuple[str, ...]] = set()
    for s in starts:
        for t in g.nodes:
            if t != s:
                out.update(tuple(p) for p in nx.all_simple_paths(g, s, t, cutoff=depth))
    return out


# Feature: 06-knowledge-rag-graph, Property 9: Cycle-safe bounded traversal
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(graph_docs=random_graph(), depth=st.integers(1, 5), data=st.data())
def test_property_9_cycle_safe_bounded_traversal(graph_docs, depth, data):
    """**Validates: Requirements 7.1, 7.2, 7.3, 7.4**"""
    nodes_doc, edges_doc = graph_docs
    g = build(nodes_doc, edges_doc)
    starts = data.draw(st.lists(st.sampled_from(sorted(g.nodes)), min_size=1, max_size=3))
    big = 10_000
    fwd = g.forward_paths(starts, depth, max_paths=big)
    back = g.backward_paths(starts, depth, max_paths=big)
    for paths, forward in ((fwd, True), (back, False)):
        seen = [p.nodes for p in paths]
        assert len(seen) == len(set(seen))  # each distinct path once
        for p in paths:
            assert len(set(p.nodes)) == len(p.nodes)  # simple
            assert 1 <= len(p.steps) <= depth and p.nodes[0] in starts
            for step, (a, b) in zip(p.steps, zip(p.nodes, p.nodes[1:])):
                assert (step.from_node, step.to_node) == (a, b) and step.edges
                for ref in step.edges:
                    assert ref.id in g.edges and ref.type in CAUSAL_EDGE_TYPES
                    assert _oriented(ref) == ((a, b) if forward else (b, a))
                    assert ref.chunk_id == CHUNK and ref.verification_status in STATUSES
    assert {p.nodes for p in fwd} == _brute_force(nodes_doc, edges_doc, set(starts), depth)
    assert len(g.forward_paths(starts, depth)) <= 50
    # Backward on the graph equals forward on the reversed causal view.
    rev_edges = copy.deepcopy(edges_doc)
    for e in rev_edges["edges"]:
        e["source"], e["target"] = e["target"], e["source"]
    reversed_graph = build(nodes_doc, rev_edges)
    assert {p.nodes for p in back} == {p.nodes for p in reversed_graph.forward_paths(starts, depth, max_paths=big)}


def _reorder(value):
    if isinstance(value, dict):
        return {k: _reorder(value[k]) for k in reversed(list(value))}
    if isinstance(value, list):
        return [_reorder(v) for v in value]
    return value


@st.composite
def rich_graph(draw):
    nodes_doc, edges_doc = draw(random_graph())
    words = st.text("abcdefghijklmnopqrstuvwxyz ", min_size=1, max_size=12)
    for n in nodes_doc["nodes"]:
        n["aliases"] = draw(st.lists(words, max_size=3))
        n["domains"] = draw(st.lists(st.sampled_from(sorted(kg_mod.GRAPH_DOMAINS)), max_size=2, unique=True))
    for e in edges_doc["edges"]:
        e["conditions"] = draw(st.lists(words, max_size=2))
        e["evidence"]["page_start"] = draw(st.none() | st.integers(1, 5))
        e["evidence"]["page_end"] = draw(st.none() | st.integers(5, 9))
    return nodes_doc, edges_doc


# Feature: 06-knowledge-rag-graph, Property 10: Graph files round trip and version stability
@settings(max_examples=100, deadline=None)
@given(graph_docs=rich_graph(), rnd=st.randoms(use_true_random=False))
def test_property_10_round_trip_and_version_stability(graph_docs, rnd):
    """**Validates: Requirements 6.1, 7.6**"""
    g = build(*graph_docs)
    canon = g.canonical_documents()
    again = build(json.loads(json.dumps(canon["nodes"])), json.loads(json.dumps(canon["edges"])))
    assert again.canonical_documents() == canon
    assert (again.checksum, again.graph_version) == (g.checksum, g.graph_version)
    nodes_doc, edges_doc = copy.deepcopy(graph_docs)
    rnd.shuffle(nodes_doc["nodes"])
    rnd.shuffle(edges_doc["edges"])
    shuffled = build(_reorder(nodes_doc), _reorder(edges_doc))
    assert shuffled.checksum == g.checksum and shuffled.graph_version == g.graph_version


TAMIL = "அஆஇஈஉஊஎஏஐஒஓகஙசஞடணதநபமயரலவழளறன"
EN_WORD = st.text("abcdefghijklmnopqrstuvwxyz", min_size=3, max_size=10)


@st.composite
def alias_case(draw):
    if draw(st.booleans()):
        alias = " ".join(draw(st.lists(EN_WORD, min_size=1, max_size=2)))
        alias = draw(st.sampled_from([alias, alias.upper(), alias.title()]))
        filler = st.text("abcdefghijklmnopqrstuvwxyz0123456789 ", max_size=30)
        text = f"{draw(filler)} {alias} {draw(filler)}"  # English alias as a word
    else:
        alias = draw(st.text(TAMIL, min_size=1, max_size=6))
        filler = st.text(TAMIL + " abc", max_size=20)
        text = draw(filler) + alias + draw(filler)  # Tamil alias as a substring
    return alias, text


# Feature: 06-knowledge-rag-graph, Property 11: Alias matching
@settings(max_examples=100, deadline=None)
@given(case=alias_case(), node_type=st.sampled_from(["symptom", "asset"]),
       extra=st.lists(EN_WORD, max_size=2), domains=st.lists(st.sampled_from(["roads", "drainage"]), max_size=1))
def test_property_11_alias_matching(case, node_type, extra, domains):
    """**Validates: Requirements 7.5**"""
    alias, text = case
    target = node(f"{node_type}:target", label="target node label", aliases=[*extra, alias])
    others = [node("symptom:other", label="zzqq distractor"), node("failure_mechanism:fm", label=alias)]
    g = build(*docs([target, *others], []))
    matches = g.match_nodes(text, domains)
    hit = next((m for m in matches if m.node_id == target["id"]), None)
    assert hit is not None
    assert normalize_text(alias) in hit.matched_terms
    assert all(m.type in {"symptom", "asset"} for m in matches)  # failure_mechanism never matches
    assert matches == sorted(matches, key=lambda m: (-m.score, m.node_id))
