"""Evidence assembly for incident reasoning (Spec 07, Requirements 1.6-1.8, 4.1, 4.2, 4.6).

Steps, all deterministic apart from the retriever's own ranking:
1. Match graph nodes on the server-side match text (all members; never sent to a provider).
2. Backward paths at depth `INTELLIGENCE_GRAPH_DEPTH` (3) from the matched nodes; forward paths at
   the same depth from the matched nodes plus the failure mechanisms on those backward paths. Each
   list is sorted by (length, edge id tuple) and capped at `INTELLIGENCE_MAX_PATHS`.
3. Retrieval with the English context query extended by matched node labels, filtered by domains.
4. Citation ids: `C1..Cn` in retrieval order; `G1..Gm` for distinct path edges in ascending edge id.
5. Candidate_Risks `R1..Rk`: one per consequence node reached by a forward path (shortest path kept),
   with severity caps from `risk_rules` and template wording containing no numbers or dates.

Retrieved chunk text and graph text are untrusted data; they are only fenced into the prompt.
A retriever failure is recorded as `retrieval_status="unavailable"` with no chunks. A graph load
failure raises `KnowledgeUnavailableError` so the job can retry and finally record `failed`.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from app.intelligence.reasoning.context import IncidentContext, extend_query
from app.intelligence.reasoning.prompts import CHUNK_CHARS
from app.intelligence.reasoning.risk_rules import RISK_RULES_VERSION, severity_cap
from app.intelligence.reasoning.validate import CandidateRiskRef, EdgeRef, EvidenceSet

logger = logging.getLogger(__name__)

EXCERPT_CHARS = 300
COLLECT_PATHS = 500  # requested from the graph before our own sort and cap
CONSEQUENCE = "consequence"
ASSET = "asset"
FAILURE_MECHANISM = "failure_mechanism"
UNVERIFIED = "unverified"

Retriever = Callable[..., Awaitable[Any]]


class KnowledgeUnavailableError(Exception):
    """The Spec 06 graph could not be loaded or traversed."""

    code = "knowledge_unavailable"
    retryable = True


# --------------------------------------------------------------------------- data types


@dataclass(frozen=True)
class ChunkCitation:
    ref: str
    chunk_id: str
    source_id: str | None
    title: str | None
    publisher: str | None
    url: str | None
    domain: str | None
    section_path: str | None
    page_start: int | None
    page_end: int | None
    text: str  # up to 800 chars, shown to the model
    licensing_note: str | None = None

    @property
    def excerpt(self) -> str:
        return self.text[:EXCERPT_CHARS]

    def prompt_fields(self) -> dict[str, Any]:
        return {
            "ref": self.ref, "title": self.title, "publisher": self.publisher, "section": self.section_path,
            "pages": _pages(self.page_start, self.page_end), "text": self.text[:CHUNK_CHARS],
        }

    def snapshot(self) -> dict[str, Any]:
        return {
            "citation_id": self.ref, "chunk_id": self.chunk_id, "source_id": self.source_id, "title": self.title,
            "publisher": self.publisher, "url": self.url, "domain": self.domain, "section_path": self.section_path,
            "page_start": self.page_start, "page_end": self.page_end, "excerpt": self.excerpt,
            "licensing_note": self.licensing_note,
        }


@dataclass(frozen=True)
class EdgeCitation:
    ref: str
    edge: Any  # app.knowledge.graph.EdgeRef

    def prompt_fields(self, labels: Mapping[str, str]) -> dict[str, Any]:
        e = self.edge
        return {
            "ref": self.ref, "type": e.type, "from": labels.get(e.source, e.source), "to": labels.get(e.target, e.target),
            "conditions": list(e.conditions), "explanation": e.explanation, "verification": e.verification_status,
            "source_excerpt": (e.excerpt or "")[:EXCERPT_CHARS] or None,
            "source_summary": (getattr(e, "summary", None) or "")[:EXCERPT_CHARS] or None,
        }

    def snapshot(self) -> dict[str, Any]:
        e = self.edge
        return {
            "citation_id": self.ref, "edge_id": e.id, "type": e.type, "source": e.source, "target": e.target,
            "conditions": list(e.conditions), "explanation": e.explanation,
            "verification_status": e.verification_status, "source_id": e.source_id, "chunk_id": e.chunk_id,
            "page_start": e.page_start, "page_end": e.page_end, "section": e.section,
            "excerpt": (e.excerpt or "")[:EXCERPT_CHARS] or None, "department_code": e.department_code,
            "summary": (getattr(e, "summary", None) or "")[:EXCERPT_CHARS] or None,
        }


@dataclass(frozen=True)
class CandidateRisk:
    ref: str
    consequence_node_id: str
    consequence_label: str
    path_nodes: tuple[str, ...]
    affected_asset_ids: tuple[str, ...]
    edge_ids: tuple[str, ...]
    conditions: tuple[str, ...]
    chunk_ids: tuple[str, ...]
    severity_cap: str
    uncertainty: str  # "high" if any edge is unverified, else "moderate"; never "low" before inspection
    template_summary: str
    template_action: str

    def as_ref(self) -> CandidateRiskRef:
        return CandidateRiskRef(
            consequence_node_id=self.consequence_node_id, consequence_label=self.consequence_label,
            affected_asset_ids=list(self.affected_asset_ids), edge_ids=list(self.edge_ids),
            conditions=list(self.conditions), chunk_ids=list(self.chunk_ids), severity_cap=self.severity_cap,
            uncertainty=self.uncertainty, template_summary=self.template_summary,
            template_action=self.template_action,
        )

    def prompt_fields(self, edge_refs: Mapping[str, str]) -> dict[str, Any]:
        return {
            "ref": self.ref, "consequence": self.consequence_label, "severity_cap": self.severity_cap,
            "path_edges": [edge_refs.get(e, e) for e in self.edge_ids], "conditions": list(self.conditions),
            "template": self.template_summary,
        }

    def snapshot(self) -> dict[str, Any]:
        return {
            "ref": self.ref, "consequence_node_id": self.consequence_node_id,
            "consequence_label": self.consequence_label, "path_nodes": list(self.path_nodes),
            "affected_asset_ids": list(self.affected_asset_ids), "edge_ids": list(self.edge_ids),
            "conditions": list(self.conditions), "chunk_ids": list(self.chunk_ids),
            "severity_cap": self.severity_cap, "uncertainty": self.uncertainty,
            "template_summary": self.template_summary, "template_action": self.template_action,
        }


@dataclass
class AssembledEvidence:
    retrieval_status: str  # "ok" | "insufficient_evidence" | "unavailable" | "skipped"
    retrieval_query: str
    chunks: list[ChunkCitation]
    matched_nodes: list[dict[str, Any]]
    backward_paths: list[Any]  # GraphPath
    forward_paths: list[Any]
    edges: list[EdgeCitation]
    candidates: list[CandidateRisk]
    node_labels: dict[str, str]
    node_types: dict[str, str]
    graph_version: str | None
    knowledge_version: str | None
    evidence_set: EvidenceSet
    limitations: list[str] = field(default_factory=list)
    retrieval_degraded: list[str] = field(default_factory=list)
    # MANAGED_BY edges from assets on the paths to department nodes (display only, never reasoning input).
    managed_by: list[dict[str, Any]] = field(default_factory=list)

    @property
    def insufficient(self) -> bool:
        """Requirement 1.8: no retrieved chunk and no graph path."""
        return not self.chunks and not self.backward_paths and not self.forward_paths

    @property
    def matched_asset_node_ids(self) -> tuple[str, ...]:
        return tuple(m["node_id"] for m in self.matched_nodes if m.get("type") == ASSET)

    def prompt_items(self, context: IncidentContext) -> dict[str, Any]:
        """Keyword arguments for `prompts.build_user_prompt`."""
        edge_refs = {c.edge.id: c.ref for c in self.edges}
        return {
            "observations": [o.prompt_fields() for o in context.observations],
            "chunks": [c.prompt_fields() for c in self.chunks],
            "edges": [c.prompt_fields(self.node_labels) for c in self.edges],
            "candidates": [r.prompt_fields(edge_refs) for r in self.candidates],
            "domains": list(context.domains),
        }

    def retrieval_snapshot(self) -> dict[str, Any]:
        return {
            "status": self.retrieval_status,
            "query_sha256": hashlib.sha256(self.retrieval_query.encode("utf-8")).hexdigest(),
            "insufficient": not self.chunks,
            "degraded": list(self.retrieval_degraded),
            "knowledge_version": self.knowledge_version,
            "citations": [c.snapshot() for c in self.chunks],
        }

    def graph_snapshot(self) -> dict[str, Any]:
        return {
            "graph_version": self.graph_version,
            "matched_nodes": list(self.matched_nodes),
            "backward": [_path_snapshot(p) for p in self.backward_paths],
            "forward": [_path_snapshot(p) for p in self.forward_paths],
            "edges": {c.ref: c.snapshot() for c in self.edges},
            "nodes": {
                n: {"label": self.node_labels.get(n, n), "type": self.node_types.get(n)}
                for n in sorted(_path_node_ids([*self.backward_paths, *self.forward_paths]) | {
                    m["node_id"] for m in self.matched_nodes} | {e["target"] for e in self.managed_by})
            },
            "managed_by": list(self.managed_by),
        }

    def risks_snapshot(self) -> dict[str, Any]:
        return {"rules_version": RISK_RULES_VERSION, "candidates": [r.snapshot() for r in self.candidates]}


# --------------------------------------------------------------------------- pure helpers


def _pages(start: int | None, end: int | None) -> str | None:
    if start is None:
        return None
    return str(start) if end in (None, start) else f"{start}-{end}"


def edge_sort_key(edge_id: str) -> tuple[int, str]:
    """Ascending edge id: numeric part first (e-999 < e-1000), then the id itself."""
    m = re.search(r"(\d+)$", edge_id)
    return (int(m.group(1)) if m else -1, edge_id)


def _path_key(path: Any) -> tuple[int, tuple[tuple[int, str], ...]]:
    return (len(path.nodes), tuple(edge_sort_key(e) for e in path.edge_ids))


def cap_paths(paths: Iterable[Any], limit: int) -> list[Any]:
    return sorted(paths, key=_path_key)[:limit]


def _path_node_ids(paths: Iterable[Any]) -> set[str]:
    return {n for p in paths for n in p.nodes}


def _path_snapshot(path: Any) -> dict[str, Any]:
    return {"nodes": list(path.nodes), "edge_ids": list(path.edge_ids), "weakest_status": path.weakest_status}


def path_edges(paths: Iterable[Any]) -> list[Any]:
    """Distinct edges over all paths, sorted by ascending edge id."""
    by_id: dict[str, Any] = {}
    for p in paths:
        for step in p.steps:
            for e in step.edges:
                by_id.setdefault(e.id, e)
    return [by_id[k] for k in sorted(by_id, key=edge_sort_key)]


def assign_chunk_ids(hits: Sequence[Any]) -> list[tuple[str, Any]]:
    """`C1..Cn` in retrieval order; a repeated chunk id keeps its first position."""
    seen: set[str] = set()
    out: list[tuple[str, Any]] = []
    for hit in hits:
        if hit.chunk_id in seen:
            continue
        seen.add(hit.chunk_id)
        out.append((f"C{len(out) + 1}", hit))
    return out


def assign_edge_ids(paths: Iterable[Any]) -> list[EdgeCitation]:
    return [EdgeCitation(f"G{i}", e) for i, e in enumerate(path_edges(paths), start=1)]


def forward_start_ids(matched_ids: Sequence[str], backward: Iterable[Any], nodes: Mapping[str, Any]) -> list[str]:
    """Matched nodes, then failure mechanisms reached by the capped backward paths (sorted).

    In the curated graph, symptoms rarely have outgoing causal edges; conditional risks follow
    from the possible mechanisms behind them. Every risk still comes from a forward path.
    """
    mechanisms = sorted({
        n for p in backward for n in p.nodes[1:] if _node_attr(nodes, n, "type", None) == FAILURE_MECHANISM
    })
    return list(dict.fromkeys([*matched_ids, *mechanisms]))


def _node_attr(nodes: Mapping[str, Any], node_id: str, attr: str, default: Any) -> Any:
    node = nodes.get(node_id)
    return getattr(node, attr, default) if node is not None else default


def _template(consequence: str, assets: Sequence[str], conditions: Sequence[str], cap: str) -> tuple[str, str]:
    cond = "; ".join(conditions[:3]) if conditions else "the observed conditions continue"
    where = ", ".join(assets[:3]) if assets else "the affected infrastructure"
    summary = (
        f"If {cond}, the observed problem may progress to: {consequence}. "
        f"Scenario-based conditional risk affecting {where}; field inspection is required."
    )
    if cap == "critical":
        action = (
            "Keep people away from the hazard and contact emergency or utility services; "
            f"inspect {where} only with appropriate isolation and protective procedures."
        )
    else:
        action = f"Inspect {where} for signs of {consequence.lower()} and escalate if a hazard is confirmed."
    return summary, action


def candidate_risks(forward_paths: Iterable[Any], nodes: Mapping[str, Any]) -> list[CandidateRisk]:
    """One Candidate_Risk per consequence node that ends a forward path; the shortest path is kept.

    `nodes` maps node id to an object with `type`, `label` and `aliases` (Spec 06 GraphNode).
    Paths that do not end at a consequence node produce nothing.
    """
    best: dict[str, Any] = {}
    for path in forward_paths:
        if len(path.nodes) < 2:
            continue
        end = path.nodes[-1]
        if _node_attr(nodes, end, "type", None) != CONSEQUENCE:
            continue
        if end not in best or _path_key(path) < _path_key(best[end]):
            best[end] = path

    out: list[CandidateRisk] = []
    for end in sorted(best):
        path = best[end]
        label = _node_attr(nodes, end, "label", end)
        cap = severity_cap(end, label, _node_attr(nodes, end, "aliases", ()))
        edges = [e for step in path.steps for e in step.edges]
        assets = tuple(n for n in path.nodes if _node_attr(nodes, n, "type", None) == ASSET)
        asset_labels = [_node_attr(nodes, n, "label", n) for n in assets]
        conditions = tuple(dict.fromkeys(c for e in edges for c in e.conditions))
        chunk_ids = tuple(dict.fromkeys(e.chunk_id for e in edges if getattr(e, "chunk_id", None)))
        uncertainty = "high" if any(e.verification_status == UNVERIFIED for e in edges) else "moderate"
        summary, action = _template(label, asset_labels, conditions, cap)
        out.append(CandidateRisk(
            ref="", consequence_node_id=end, consequence_label=label, path_nodes=tuple(path.nodes),
            affected_asset_ids=assets, edge_ids=tuple(path.edge_ids), conditions=conditions,
            chunk_ids=chunk_ids, severity_cap=cap, uncertainty=uncertainty,
            template_summary=summary, template_action=action,
        ))
    # Deterministic R ids: shortest path first, then edge ids, then consequence id.
    out.sort(key=lambda r: (len(r.path_nodes), tuple(edge_sort_key(e) for e in r.edge_ids), r.consequence_node_id))
    return [replace(r, ref=f"R{i}") for i, r in enumerate(out, start=1)]


def build_evidence_set(
    context: IncidentContext, chunks: Sequence[ChunkCitation], edges: Sequence[EdgeCitation],
    candidates: Sequence[CandidateRisk], node_labels: Mapping[str, str],
) -> EvidenceSet:
    edge_refs = {c.edge.id: c.ref for c in edges}
    texts: list[str] = []
    for o in context.observations:
        texts.extend(str(v) for v in o.prompt_fields().values() if v not in (None, "", []))
    texts.extend(c.text[:CHUNK_CHARS] for c in chunks)
    for c in edges:
        texts.extend(str(v) for v in c.prompt_fields(node_labels).values() if v not in (None, "", []))
    for r in candidates:
        texts.extend(str(v) for v in r.prompt_fields(edge_refs).values() if v not in (None, "", []))
    return EvidenceSet(
        observations=context.observation_map,
        chunks={c.ref: c.chunk_id for c in chunks},
        edges={c.ref: EdgeRef(edge_id=c.edge.id, verification_status=c.edge.verification_status) for c in edges},
        candidates={r.ref: r.as_ref() for r in candidates},
        evidence_text="\n".join(texts),
    )


# --------------------------------------------------------------------------- assembly (I/O)


async def _licensing_notes(session: Any, source_ids: Sequence[str]) -> dict[str, str | None]:
    if session is None or not source_ids:
        return {}
    try:
        from sqlalchemy import select

        from app.knowledge.models import KnowledgeDocument

        rows = await session.execute(
            select(KnowledgeDocument.source_id, KnowledgeDocument.licensing)
            .where(KnowledgeDocument.source_id.in_(list(source_ids)))
        )
        return {sid: lic for sid, lic in rows.all()}
    except Exception:  # noqa: BLE001  (metadata is optional; null when absent)
        logger.info("Licensing lookup unavailable")
        return {}


async def _retrieve(session: Any, retriever: Retriever | None, query: str, domains: Sequence[str],
                    limit: int) -> tuple[str, list[Any], list[str], str | None]:
    """Returns (status, hits, degraded, knowledge_version). Failures never raise."""
    if not query:
        return "skipped", [], [], None
    try:
        if retriever is None:
            from app.knowledge.retrieval import hybrid_search as retriever  # Spec 06; lazy
        dialect = session.get_bind().dialect.name if session is not None else None
        if dialect == "postgresql":
            async with session.begin_nested():  # a failed query must not abort the job transaction
                result = await retriever(session, query, domains=list(domains), limit=limit)
        else:
            result = await retriever(session, query, domains=list(domains), limit=limit)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Retrieval unavailable", extra={"code": type(exc).__name__})
        return "unavailable", [], [], None
    hits = list(getattr(result, "hits", []) or [])
    status = getattr(result, "status", "ok" if hits else "insufficient_evidence")
    return status, hits, list(getattr(result, "degraded", []) or []), getattr(result, "knowledge_version", None)


async def assemble_evidence(
    session: Any,
    context: IncidentContext,
    *,
    retriever: Retriever | None = None,
    graph: Any = None,
    settings: Any = None,
) -> AssembledEvidence:
    """Gather retrieval results, graph paths and Candidate_Risks for one incident context."""
    if settings is None:
        from app.core.config import get_settings

        settings = get_settings()
    depth = int(settings.INTELLIGENCE_GRAPH_DEPTH)
    max_paths = int(settings.INTELLIGENCE_MAX_PATHS)
    limit = int(settings.INTELLIGENCE_RETRIEVAL_LIMIT)

    try:
        if graph is None:
            from app.knowledge.graph import get_knowledge_graph  # Spec 06; lazy

            graph = get_knowledge_graph()
        nodes: Mapping[str, Any] = graph.nodes
        matches = graph.match_nodes(context.match_text, list(context.domains)) if context.match_text else []
        start_ids = [m.node_id for m in matches]
        backward = cap_paths(graph.backward_paths(start_ids, depth, max_paths=COLLECT_PATHS), max_paths) if start_ids else []
        forward_ids = forward_start_ids(start_ids, backward, nodes)
        forward = cap_paths(graph.forward_paths(forward_ids, depth, max_paths=COLLECT_PATHS), max_paths) if forward_ids else []
        graph_version = str(getattr(graph, "graph_version", "") or "") or None
    except Exception as exc:
        raise KnowledgeUnavailableError(type(exc).__name__) from exc

    matched = [
        {"node_id": m.node_id, "type": m.type, "label": m.label, "matched_terms": list(m.matched_terms)}
        for m in matches
    ]
    query = extend_query(context.retrieval_query, [m.label for m in matches])
    status, hits, degraded, knowledge_version = await _retrieve(session, retriever, query, context.domains, limit)

    numbered = assign_chunk_ids(hits)
    notes = await _licensing_notes(session, sorted({h.source_id for _, h in numbered if getattr(h, "source_id", None)}))
    chunks = [
        ChunkCitation(
            ref=ref, chunk_id=h.chunk_id, source_id=getattr(h, "source_id", None), title=getattr(h, "title", None),
            publisher=getattr(h, "publisher", None), url=getattr(h, "url", None), domain=getattr(h, "domain", None),
            section_path=getattr(h, "section_path", None), page_start=getattr(h, "page_start", None),
            page_end=getattr(h, "page_end", None), text=(getattr(h, "text", "") or "")[:CHUNK_CHARS],
            licensing_note=notes.get(getattr(h, "source_id", None) or ""),
        )
        for ref, h in numbered
    ]
    edges = assign_edge_ids([*backward, *forward])
    candidates = candidate_risks(forward, nodes)
    labels = {nid: _node_attr(nodes, nid, "label", nid) for nid in _path_node_ids([*backward, *forward])}
    labels.update({m["node_id"]: m["label"] for m in matched})
    managed_by = _managed_by(graph, {n for n in labels if _node_attr(nodes, n, "type", None) == ASSET})
    for e in managed_by:
        labels.setdefault(e["target"], _node_attr(nodes, e["target"], "label", e["target"]))
    types = {nid: _node_attr(nodes, nid, "type", None) for nid in labels}

    limitations: list[str] = list(context.limitations)
    if status == "unavailable":
        limitations.append("Engineering source retrieval was unavailable; no source excerpts were used.")
    elif not chunks:
        limitations.append("No sufficiently relevant engineering source excerpt was found.")
    if not matches:
        limitations.append("No curated knowledge graph node matched the reports.")

    return AssembledEvidence(
        retrieval_status=status, retrieval_query=query, chunks=chunks, matched_nodes=matched,
        backward_paths=backward, forward_paths=forward, edges=edges, candidates=candidates,
        node_labels=labels, node_types=types, graph_version=graph_version, knowledge_version=knowledge_version,
        evidence_set=build_evidence_set(context, chunks, edges, candidates, labels),
        limitations=limitations, retrieval_degraded=degraded, managed_by=managed_by,
    )


def _managed_by(graph: Any, asset_ids: set[str]) -> list[dict[str, Any]]:
    """MANAGED_BY edges whose source is one of the given assets, sorted by edge id."""
    try:
        edges = list(getattr(graph, "edges", {}).values())
    except Exception:  # noqa: BLE001  (fakes without an edge map)
        return []
    out = []
    for e in edges:
        if getattr(e, "type", None) == "MANAGED_BY" and getattr(e, "source", None) in asset_ids:
            ev = getattr(e, "evidence", None)
            out.append({"edge_id": e.id, "source": e.source, "target": e.target,
                        "department_code": getattr(ev, "department_code", None)})
    return sorted(out, key=lambda x: edge_sort_key(x["edge_id"]))
