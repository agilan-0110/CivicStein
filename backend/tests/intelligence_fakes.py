"""Fakes for Spec 07 intelligence tests: retriever, small knowledge graph and reasoning provider.

All content is synthetic. The graph is a real `KnowledgeGraph` built from a handful of synthetic
nodes and edges, so traversal and matching use the Spec 06 implementation.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from app.intelligence.providers import ProviderError
from app.knowledge.graph import GraphEdge, GraphNode, KnowledgeGraph, SourceEvidence

CHUNK_LEAK = "kc_" + "a" * 32
CHUNK_ROAD = "kc_" + "b" * 32
SYNTHETIC_TEXT = {
    CHUNK_LEAK: "Leakage from distribution mains is commonly traced to joint failure or pipe corrosion; "
                "inspection of the valve chamber and joints is recommended.",
    CHUNK_ROAD: "Water escaping from buried pipes can wash out the sub-base and form a cavity under the "
                "pavement, leading to settlement of the road surface.",
}


def fake_graph() -> KnowledgeGraph:
    nodes = [
        GraphNode(id="symptom:water_leak", type="symptom", label="water leak",
                  aliases=("leaking", "burst pipe", "pipe leak"), domains=("water_supply",)),
        GraphNode(id="symptom:pothole", type="symptom", label="pothole", aliases=("road damage",), domains=("roads",)),
        GraphNode(id="asset:water_main", type="asset", label="water main", aliases=("distribution main",),
                  domains=("water_supply",)),
        GraphNode(id="failure_mechanism:joint_failure", type="failure_mechanism", label="Pipe joint failure",
                  domains=("water_supply",)),
        GraphNode(id="consequence:road_cavity", type="consequence", label="Road sub-base cavity",
                  domains=("roads",)),
        GraphNode(id="department:water", type="department", label="Water Supply Department"),
    ]
    edges = [
        GraphEdge(id="e-001", type="MAY_CAUSE", source="failure_mechanism:joint_failure", target="symptom:water_leak",
                  conditions=("joint deterioration",), explanation="Joint failure may cause leakage.",
                  verification_status="source_supported",
                  evidence=SourceEvidence(source_id="synthetic-water", chunk_id=CHUNK_LEAK, page_start=12,
                                          section="Leak detection", excerpt="commonly traced to joint failure")),
        GraphEdge(id="e-002", type="MAY_CAUSE", source="failure_mechanism:joint_failure",
                  target="consequence:road_cavity", conditions=("leak continues under pavement",),
                  explanation="Escaping water may wash out the road sub-base.", verification_status="source_supported",
                  evidence=SourceEvidence(source_id="synthetic-roads", chunk_id=CHUNK_ROAD, page_start=40,
                                          section="Pavement failures", excerpt="form a cavity under the pavement")),
        GraphEdge(id="e-003", type="MAY_CAUSE", source="consequence:road_cavity", target="symptom:pothole",
                  conditions=("traffic loading",), explanation="A cavity may surface as a pothole.",
                  verification_status="unverified"),
    ]
    return KnowledgeGraph({n.id: n for n in nodes}, {e.id: e for e in edges})


class BrokenGraph:
    """Raises on use, standing in for an unavailable Spec 06 graph."""

    nodes: dict[str, Any] = {}

    def match_nodes(self, *a: Any, **k: Any) -> Any:
        raise RuntimeError("graph unavailable")


def hit(chunk_id: str, *, source_id: str = "synthetic-water", domain: str = "water_supply") -> SimpleNamespace:
    return SimpleNamespace(
        chunk_id=chunk_id, source_id=source_id, title=f"Synthetic manual {source_id}", publisher="Synthetic publisher",
        url="https://example.test/manual.pdf", domain=domain, section_path="Chapter 5 > Leakage", page_start=12,
        page_end=13, text=SYNTHETIC_TEXT.get(chunk_id, "Synthetic excerpt " * 80),
    )


class FakeRetriever:
    def __init__(self, hits: list[Any] | None = None, *, fail: bool = False) -> None:
        self.hits = [hit(CHUNK_LEAK), hit(CHUNK_ROAD, source_id="synthetic-roads", domain="roads")] if hits is None else hits
        self.fail = fail
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, session: Any, query: str, *, domains: Any = None, limit: int = 6) -> Any:
        self.calls.append({"query": query, "domains": list(domains or []), "limit": limit})
        if self.fail:
            raise RuntimeError("retriever down")
        return SimpleNamespace(status="ok" if self.hits else "insufficient_evidence", hits=self.hits[:limit],
                               degraded=[], knowledge_version="synthetic-kv")


def good_output(**overrides: Any) -> dict[str, Any]:
    out = {
        "abstain": False,
        "abstain_reason": "",
        "hypotheses": [{
            "title": "Leaking pipe joint under the road",
            "mechanism": "A failed joint on the distribution main may be releasing water near the reports.",
            "observation_refs": ["O1", "O2"], "edge_refs": ["G1", "G2"], "citation_refs": ["C1", "C9"],
            "contradicting_evidence": [], "missing_evidence": ["Valve chamber inspection result"],
            "recommended_inspections": ["Inspect joints near the valve chamber"],
        }],
        "risks": [{"candidate_ref": "R1", "summary": "If the leak continues, the road sub-base may wash out.",
                   "severity": "critical", "citation_refs": ["C2"], "uncertainty_note": "Not inspected.",
                   "recommended_action": "Inspect the pavement for settlement."}],
        "limitations": ["Synthetic test data."],
    }
    out.update(overrides)
    return out


class FakeReasoningProvider:
    reasoning_model = "fake-reasoner"

    def __init__(self, output: Any = None, *, error: ProviderError | None = None) -> None:
        self.output = good_output() if output is None else output
        self.error = error
        self.calls: list[tuple[Any, ...]] = []

    async def reason_incident(self, system: str, user: str) -> Any:
        self.calls.append((system, user))
        if self.error is not None:
            raise self.error
        return self.output
