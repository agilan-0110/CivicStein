"""Curated knowledge graph: loader, validation, traversal and matching (Spec 06, REQ-K06, REQ-K07).

The files `knowledge/graph/nodes.json` and `knowledge/graph/edges.json` are the
source of truth. They are validated with Pydantic models and loaded into a
NetworkX MultiDiGraph. Every engineering edge cites a Source, a Chunk_ID, a page
or section reference and a short Excerpt; MANAGED_BY edges cite the department
seed instead.

Graph paths describe *possible* mechanisms and *conditional* risks. They never
confirm a cause; field inspection does. The Spec 05 dependency rules are kept
apart as candidate-only background context and never enter engineering paths.

Causal view (cause -> effect), used by traversal:
  MAY_CAUSE    u -> v
  AFFECTS      u -> v
  MAY_INDICATE symptom u indicates mechanism v, oriented v -> u
  DEPENDS_ON   asset u depends on asset v, oriented v -> u
REQUIRES, MANAGED_BY and MITIGATES are non-causal and appear only in `subgraph`.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import networkx as nx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.config import get_settings
from app.intelligence.correlation.rules import DOMAINS, as_graph_edges
from app.intelligence.embeddings import contains_tamil, normalize_text
from app.modules.departments.models import DEPARTMENT_SEED

GRAPH_SCHEMA_VERSION = "1"
MAX_EDGES = 60
MAX_EXCERPT_CHARS = 300
DEFAULT_DEPTH = 3
DEFAULT_MAX_PATHS = 50
DEFAULT_MATCH_LIMIT = 10
_COLLECT_CAP = 10_000  # hard bound on paths gathered before sorting

NodeType = Literal[
    "asset", "symptom", "failure_mechanism", "consequence", "department", "inspection_action", "repair_action"
]
EdgeType = Literal["MAY_CAUSE", "MAY_INDICATE", "AFFECTS", "MANAGED_BY", "REQUIRES", "DEPENDS_ON", "MITIGATES"]
VerificationStatus = Literal["source_supported", "curated_conditional", "unverified"]

NODE_TYPES: tuple[str, ...] = NodeType.__args__  # type: ignore[attr-defined]
EDGE_TYPES: tuple[str, ...] = EdgeType.__args__  # type: ignore[attr-defined]
VERIFICATION_STATUSES: tuple[str, ...] = VerificationStatus.__args__  # type: ignore[attr-defined]
CAUSAL_EDGE_TYPES = frozenset({"MAY_CAUSE", "AFFECTS", "MAY_INDICATE", "DEPENDS_ON"})
_REVERSED_CAUSAL = frozenset({"MAY_INDICATE", "DEPENDS_ON"})
MATCHABLE_NODE_TYPES = frozenset({"symptom", "asset"})
# Lower rank = stronger support.
_STATUS_RANK = {s: i for i, s in enumerate(VERIFICATION_STATUSES)}

DEPARTMENT_CODES: frozenset[str] = frozenset(code for _, code, _ in DEPARTMENT_SEED)
GRAPH_DOMAINS: frozenset[str] = frozenset(DOMAINS) | {"cross_infrastructure"}

_REPO_KNOWLEDGE = Path(__file__).resolve().parents[3] / "knowledge"
NODES_FILE = "graph/nodes.json"
EDGES_FILE = "graph/edges.json"


# ------------------------------------------------------------------ #
# Schemas
# ------------------------------------------------------------------ #

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class GraphNode(_Strict):
    id: str = Field(pattern=r"^[a-z_]+:[a-z0-9][a-z0-9_.-]*$", max_length=120)
    type: NodeType
    label: str = Field(min_length=1, max_length=200)
    aliases: tuple[str, ...] = ()  # English and Tamil
    domains: tuple[str, ...] = ()
    description: str = ""


class SourceEvidence(_Strict):
    source_id: str = Field(min_length=1)
    chunk_id: str = Field(pattern=r"^kc_[0-9a-f]{32}$")
    page_start: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)
    section: str | None = None
    # A verbatim excerpt only for sources whose licence allows redistribution; otherwise an independently
    # worded `summary` of the cited chunk (the chunk id, source and page are still verified locally).
    excerpt: str | None = None
    summary: str | None = None


class DepartmentEvidence(_Strict):
    kind: Literal["department_seed"]
    department_code: str = Field(min_length=1)


class GraphEdge(_Strict):
    id: str = Field(pattern=r"^e-\d{3,}$")
    type: EdgeType
    source: str
    target: str
    conditions: tuple[str, ...]
    explanation: str = Field(min_length=1)
    verification_status: VerificationStatus
    evidence: SourceEvidence | DepartmentEvidence | None = None


# ------------------------------------------------------------------ #
# Validation errors
# ------------------------------------------------------------------ #

@dataclass(frozen=True)
class GraphProblem:
    code: str  # e.g. duplicate_node_id, unknown_node_ref, unknown_source_id
    ref: str  # node/edge id or file position
    message: str


class GraphValidationError(ValueError):
    """Raised with every problem found; nothing is loaded when any problem exists."""

    def __init__(self, problems: Iterable[GraphProblem]) -> None:
        self.problems: tuple[GraphProblem, ...] = tuple(problems)
        super().__init__("; ".join(f"{p.code} [{p.ref}]: {p.message}" for p in self.problems))

    @property
    def codes(self) -> frozenset[str]:
        return frozenset(p.code for p in self.problems)


# ------------------------------------------------------------------ #
# Result types
# ------------------------------------------------------------------ #

@dataclass(frozen=True)
class EdgeRef:
    id: str
    type: str
    source: str  # as authored in edges.json
    target: str
    conditions: tuple[str, ...]
    explanation: str
    verification_status: str
    source_id: str | None
    chunk_id: str | None
    page_start: int | None
    page_end: int | None
    section: str | None
    excerpt: str | None
    department_code: str | None = None
    summary: str | None = None  # independently worded summary for non-redistributable sources

    @classmethod
    def of(cls, edge: GraphEdge) -> EdgeRef:
        ev = edge.evidence
        src = ev if isinstance(ev, SourceEvidence) else None
        dep = ev if isinstance(ev, DepartmentEvidence) else None
        return cls(
            id=edge.id, type=edge.type, source=edge.source, target=edge.target,
            conditions=edge.conditions, explanation=edge.explanation,
            verification_status=edge.verification_status,
            source_id=src.source_id if src else None, chunk_id=src.chunk_id if src else None,
            page_start=src.page_start if src else None, page_end=src.page_end if src else None,
            section=src.section if src else None, excerpt=src.excerpt if src else None,
            department_code=dep.department_code if dep else None, summary=src.summary if src else None,
        )


@dataclass(frozen=True)
class PathStep:
    from_node: str  # in traversal order
    to_node: str
    edges: tuple[EdgeRef, ...]  # parallel supporting edges merged into one step


@dataclass(frozen=True)
class GraphPath:
    nodes: tuple[str, ...]
    steps: tuple[PathStep, ...]
    weakest_status: str

    @property
    def edge_ids(self) -> tuple[str, ...]:
        return tuple(e.id for s in self.steps for e in s.edges)


class PathList(list[GraphPath]):
    """A list of paths that also reports start ids absent from the graph."""

    def __init__(self, paths: Iterable[GraphPath] = (), unknown_ids: Sequence[str] = ()) -> None:
        super().__init__(paths)
        self.unknown_ids: tuple[str, ...] = tuple(unknown_ids)


@dataclass(frozen=True)
class NodeMatch:
    node_id: str
    type: str
    label: str
    score: float
    matched_terms: tuple[str, ...]


@dataclass(frozen=True)
class SubgraphView:
    nodes: tuple[GraphNode, ...]
    edges: tuple[GraphEdge, ...]
    unknown_ids: tuple[str, ...] = field(default_factory=tuple)


# ------------------------------------------------------------------ #
# Knowledge graph
# ------------------------------------------------------------------ #

def _background_rules() -> dict[str, object]:
    data = as_graph_edges()
    return {
        "kind": "background_context",
        "candidate_only": True,
        "note": "Spec 05 domain dependency heuristics; not engineering facts and never part of graph paths.",
        "version": data["version"],
        "nodes": [dict(n) for n in data["nodes"]],  # type: ignore[union-attr]
        "edges": [{**e, "candidate_only": True} for e in data["edges"]],  # type: ignore[union-attr]
    }


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _term_in(term: str, text: str) -> bool:
    if contains_tamil(term):
        return term in text  # Tamil words take suffixes
    return re.search(r"(?<!\w)" + re.escape(term), text) is not None  # English: word start


class KnowledgeGraph:
    def __init__(
        self,
        nodes: Mapping[str, GraphNode],
        edges: Mapping[str, GraphEdge],
        *,
        status: Literal["ok", "empty"] = "ok",
        missing_files: Sequence[str] = (),
    ) -> None:
        self.nodes: dict[str, GraphNode] = dict(sorted(nodes.items()))
        self.edges: dict[str, GraphEdge] = dict(sorted(edges.items()))
        self.status = status
        self.missing_files = tuple(missing_files)
        self.graph = nx.MultiDiGraph()
        self._causal = nx.MultiDiGraph()
        for node_id in self.nodes:
            self.graph.add_node(node_id)
            self._causal.add_node(node_id)
        for edge in self.edges.values():
            self.graph.add_edge(edge.source, edge.target, key=edge.id, edge=edge)
            if edge.type in CAUSAL_EDGE_TYPES:
                u, v = (edge.target, edge.source) if edge.type in _REVERSED_CAUSAL else (edge.source, edge.target)
                self._causal.add_edge(u, v, key=edge.id, edge=edge)
        self._reverse = self._causal.reverse(copy=True)
        self._terms: dict[str, tuple[str, ...]] = {}
        for node in self.nodes.values():
            if node.type in MATCHABLE_NODE_TYPES:
                terms = (normalize_text(t) for t in (node.label, *node.aliases))
                self._terms[node.id] = tuple(dict.fromkeys(t for t in terms if t))
        self.checksum: str = hashlib.sha256(_canonical_json(self.canonical_documents()).encode("utf-8")).hexdigest()
        self.graph_version: str = f"{GRAPH_SCHEMA_VERSION}:{self.checksum[:16]}"
        self.background_rules: dict[str, object] = _background_rules()

    @classmethod
    def empty(cls, missing_files: Sequence[str] = ()) -> KnowledgeGraph:
        return cls({}, {}, status="empty", missing_files=missing_files)

    # -- serialization ------------------------------------------------ #

    def canonical_documents(self) -> dict[str, dict[str, Any]]:
        """Canonical nodes.json and edges.json content (entries sorted by id)."""
        return {
            "nodes": {
                "schema_version": GRAPH_SCHEMA_VERSION,
                "nodes": [n.model_dump(mode="json") for n in self.nodes.values()],
            },
            "edges": {
                "schema_version": GRAPH_SCHEMA_VERSION,
                "edges": [e.model_dump(mode="json") for e in self.edges.values()],
            },
        }

    # -- traversal ---------------------------------------------------- #

    def backward_paths(
        self, node_ids: Sequence[str], depth: int = DEFAULT_DEPTH, *, max_paths: int = DEFAULT_MAX_PATHS
    ) -> PathList:
        """Possible causes: causal edges followed in reverse from the given nodes."""
        return self._paths(self._reverse, node_ids, depth, max_paths)

    def forward_paths(
        self, node_ids: Sequence[str], depth: int = DEFAULT_DEPTH, *, max_paths: int = DEFAULT_MAX_PATHS
    ) -> PathList:
        """Conditional risks: causal edges followed forward from the given nodes."""
        return self._paths(self._causal, node_ids, depth, max_paths)

    def _paths(self, view: nx.MultiDiGraph, node_ids: Sequence[str], depth: int, max_paths: int) -> PathList:
        max_depth = get_settings().KNOWLEDGE_GRAPH_MAX_DEPTH
        if isinstance(depth, bool) or not isinstance(depth, int) or not 1 <= depth <= max_depth:
            raise ValueError(f"depth must be an integer between 1 and {max_depth}")
        if isinstance(max_paths, bool) or not isinstance(max_paths, int) or max_paths < 1:
            raise ValueError("max_paths must be a positive integer")
        starts: list[str] = []
        unknown: list[str] = []
        for node_id in dict.fromkeys(node_ids):
            (starts if node_id in self.nodes else unknown).append(node_id)

        found: list[GraphPath] = []
        for start in starts:
            stack: list[tuple[str, ...]] = [(start,)]
            while stack and len(found) < _COLLECT_CAP:
                path = stack.pop()
                if len(path) > 1:
                    found.append(self._make_path(view, path))
                if len(path) - 1 >= depth:
                    continue
                on_path = set(path)
                for nxt in sorted(set(view.successors(path[-1])), reverse=True):
                    if nxt not in on_path:  # simple paths only; cycles cannot loop
                        stack.append((*path, nxt))
        found.sort(key=lambda p: (len(p.nodes), _STATUS_RANK[p.weakest_status], p.nodes))
        return PathList(found[:max_paths], unknown_ids=unknown)

    @staticmethod
    def _make_path(view: nx.MultiDiGraph, nodes: tuple[str, ...]) -> GraphPath:
        steps: list[PathStep] = []
        weakest = 0
        for a, b in zip(nodes, nodes[1:]):
            data = view.get_edge_data(a, b) or {}
            refs = tuple(EdgeRef.of(d["edge"]) for _, d in sorted(data.items()))
            steps.append(PathStep(a, b, refs))
            weakest = max(weakest, min(_STATUS_RANK[r.verification_status] for r in refs))
        return GraphPath(nodes=nodes, steps=tuple(steps), weakest_status=VERIFICATION_STATUSES[weakest])

    # -- matching and views ------------------------------------------ #

    def match_nodes(
        self, text: str, domains: Sequence[str] | None = None, *, limit: int = DEFAULT_MATCH_LIMIT
    ) -> list[NodeMatch]:
        """Symptom and asset nodes whose label or aliases occur in the text, best first."""
        if limit < 1:
            raise ValueError("limit must be positive")
        normalized = normalize_text(text or "")
        if not normalized:
            return []
        wanted = set(domains or ())
        matches: list[NodeMatch] = []
        for node_id, terms in self._terms.items():
            matched = tuple(t for t in terms if _term_in(t, normalized))
            if not matched:
                continue
            node = self.nodes[node_id]
            score = max(len(t) for t in matched) / max(len(t) for t in terms)
            if wanted.intersection(node.domains):
                score += 0.1
            matches.append(NodeMatch(node_id, node.type, node.label, round(score, 6), matched))
        matches.sort(key=lambda m: (-m.score, m.node_id))
        return matches[:limit]

    def subgraph(self, node_ids: Sequence[str]) -> SubgraphView:
        """The given nodes, every edge touching them (all types) and those edges' endpoints."""
        requested = list(dict.fromkeys(node_ids))
        known = {n for n in requested if n in self.nodes}
        edges = tuple(e for e in self.edges.values() if e.source in known or e.target in known)
        node_set = known | {e.source for e in edges} | {e.target for e in edges}
        return SubgraphView(
            nodes=tuple(self.nodes[n] for n in sorted(node_set)),
            edges=edges,
            unknown_ids=tuple(n for n in requested if n not in self.nodes),
        )


# ------------------------------------------------------------------ #
# Building and validation
# ------------------------------------------------------------------ #

def _short(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, e['loc'])) or '<root>'}: {e['msg']}" for e in exc.errors())


def _entries(doc: Any, key: str, file_label: str, problems: list[GraphProblem]) -> list[Any]:
    if not isinstance(doc, Mapping):
        problems.append(GraphProblem("invalid_file", file_label, "top level must be a JSON object"))
        return []
    version = doc.get("schema_version")
    if version != GRAPH_SCHEMA_VERSION:
        problems.append(
            GraphProblem("schema_version", file_label, f"schema_version {version!r} != {GRAPH_SCHEMA_VERSION!r}")
        )
    extra = set(doc) - {"schema_version", key}
    if extra:
        problems.append(GraphProblem("invalid_file", file_label, f"unexpected keys {sorted(extra)}"))
    entries = doc.get(key)
    if not isinstance(entries, list):
        problems.append(GraphProblem("invalid_file", file_label, f"'{key}' must be a list"))
        return []
    return entries


def _ref(raw: Any, fallback: str) -> str:
    if isinstance(raw, Mapping) and isinstance(raw.get("id"), str) and raw["id"]:
        return raw["id"]
    return fallback


def build_knowledge_graph(
    nodes_doc: Any,
    edges_doc: Any,
    *,
    source_ids: Iterable[str],
    department_codes: Iterable[str] = DEPARTMENT_CODES,
    restricted_sources: Iterable[str] = (),
) -> KnowledgeGraph:
    """Validate nodes/edges documents and build the graph; raise GraphValidationError listing every problem."""
    problems: list[GraphProblem] = []
    known_sources = frozenset(source_ids)
    restricted = frozenset(restricted_sources)
    known_departments = frozenset(department_codes)
    raw_nodes = _entries(nodes_doc, "nodes", NODES_FILE, problems)
    raw_edges = _entries(edges_doc, "edges", EDGES_FILE, problems)

    nodes: dict[str, GraphNode] = {}
    seen_node_ids: set[str] = set()
    for i, raw in enumerate(raw_nodes):
        ref = _ref(raw, f"nodes[{i}]")
        if isinstance(raw, Mapping) and isinstance(raw.get("id"), str):
            if raw["id"] in seen_node_ids:
                problems.append(GraphProblem("duplicate_node_id", ref, "node id appears more than once"))
                continue
            seen_node_ids.add(raw["id"])
        if not isinstance(raw, Mapping):
            problems.append(GraphProblem("schema_error", ref, "node must be an object"))
            continue
        if raw.get("type") not in NODE_TYPES:
            problems.append(GraphProblem("unknown_node_type", ref, f"unknown node type {raw.get('type')!r}"))
            continue
        try:
            node = GraphNode.model_validate(dict(raw))
        except ValidationError as exc:
            problems.append(GraphProblem("schema_error", ref, _short(exc)))
            continue
        if node.id.split(":", 1)[0] != node.type:
            problems.append(GraphProblem("invalid_node_id", ref, f"id prefix must be the node type '{node.type}'"))
            continue
        bad_domains = [d for d in node.domains if d not in GRAPH_DOMAINS]
        if bad_domains:
            problems.append(GraphProblem("unknown_domain", ref, f"unknown domains {bad_domains}"))
            continue
        nodes[node.id] = node

    if len(raw_edges) > MAX_EDGES:
        problems.append(GraphProblem("too_many_edges", EDGES_FILE, f"{len(raw_edges)} edges > {MAX_EDGES}"))

    edges: dict[str, GraphEdge] = {}
    seen_edge_ids: set[str] = set()
    for i, raw in enumerate(raw_edges):
        ref = _ref(raw, f"edges[{i}]")
        if isinstance(raw, Mapping) and isinstance(raw.get("id"), str):
            if raw["id"] in seen_edge_ids:
                problems.append(GraphProblem("duplicate_edge_id", ref, "edge id appears more than once"))
                continue
            seen_edge_ids.add(raw["id"])
        if not isinstance(raw, Mapping):
            problems.append(GraphProblem("schema_error", ref, "edge must be an object"))
            continue
        if raw.get("type") not in EDGE_TYPES:
            problems.append(GraphProblem("unknown_edge_type", ref, f"unknown edge type {raw.get('type')!r}"))
            continue
        try:
            edge = GraphEdge.model_validate(dict(raw))
        except ValidationError as exc:
            problems.append(GraphProblem("schema_error", ref, _short(exc)))
            continue
        edge_problems: list[GraphProblem] = []
        for end in (edge.source, edge.target):
            if end not in seen_node_ids:
                edge_problems.append(GraphProblem("unknown_node_ref", ref, f"references unknown node {end!r}"))
        ev = edge.evidence
        if edge.type == "MANAGED_BY":
            if not isinstance(ev, DepartmentEvidence):
                edge_problems.append(
                    GraphProblem("missing_department_evidence", ref, "MANAGED_BY needs department_seed evidence")
                )
            elif ev.department_code not in known_departments:
                edge_problems.append(
                    GraphProblem("unknown_department_code", ref, f"unknown department code {ev.department_code!r}")
                )
        elif not isinstance(ev, SourceEvidence):
            edge_problems.append(GraphProblem("missing_evidence", ref, "engineering edge needs source evidence"))
        else:
            if ev.source_id not in known_sources:
                edge_problems.append(
                    GraphProblem("unknown_source_id", ref, f"source {ev.source_id!r} not in sources.json")
                )
            excerpt, summary = (ev.excerpt or "").strip(), (ev.summary or "").strip()
            text = excerpt or summary
            if bool(excerpt) == bool(summary) or len(text) > MAX_EXCERPT_CHARS:
                edge_problems.append(GraphProblem(
                    "invalid_excerpt", ref, f"needs exactly one of excerpt or summary, 1-{MAX_EXCERPT_CHARS} characters"))
            if excerpt and ev.source_id in restricted:
                edge_problems.append(GraphProblem(
                    "restricted_excerpt", ref, f"source {ev.source_id!r} is not redistributable; use a summary"))
            if ev.page_start is None and not (ev.section or "").strip():
                edge_problems.append(GraphProblem("missing_reference", ref, "needs a page or section reference"))
            if ev.page_start is not None and ev.page_end is not None and ev.page_start > ev.page_end:
                edge_problems.append(GraphProblem("invalid_pages", ref, "page_start > page_end"))
        if edge_problems:
            problems.extend(edge_problems)
            continue
        edges[edge.id] = edge

    if problems:
        raise GraphValidationError(problems)
    return KnowledgeGraph(nodes, edges)


# ------------------------------------------------------------------ #
# Files and cache
# ------------------------------------------------------------------ #

def knowledge_dir() -> Path:
    configured = get_settings().KNOWLEDGE_DIR
    return Path(configured) if configured else _REPO_KNOWLEDGE


def load_source_ids(sources_path: Path) -> frozenset[str]:
    """Source ids listed in sources.json (missing file -> no known sources)."""
    if not sources_path.is_file():
        return frozenset()
    data = json.loads(sources_path.read_text(encoding="utf-8"))
    entries = data.get("sources", []) if isinstance(data, Mapping) else []
    return frozenset(s["id"] for s in entries if isinstance(s, Mapping) and isinstance(s.get("id"), str))


def load_restricted_source_ids(sources_path: Path) -> frozenset[str]:
    """Sources whose `github_redistributable` is not true: their text must not be quoted in committed files."""
    if not sources_path.is_file():
        return frozenset()
    data = json.loads(sources_path.read_text(encoding="utf-8"))
    entries = data.get("sources", []) if isinstance(data, Mapping) else []
    return frozenset(s["id"] for s in entries if isinstance(s, Mapping) and isinstance(s.get("id"), str)
                     and s.get("github_redistributable") is not True)


def load_knowledge_graph(directory: Path | None = None) -> KnowledgeGraph:
    """Load and validate the graph files.

    Both files absent -> an empty graph with status "empty" (curation pending).
    One file absent, invalid JSON or any validation problem -> GraphValidationError.
    """
    base = directory or knowledge_dir()
    paths = {NODES_FILE: base / NODES_FILE, EDGES_FILE: base / EDGES_FILE}
    missing = [label for label, path in paths.items() if not path.is_file()]
    if len(missing) == len(paths):
        return KnowledgeGraph.empty(missing_files=missing)
    if missing:
        raise GraphValidationError(GraphProblem("missing_file", label, "file not found") for label in missing)
    docs: dict[str, Any] = {}
    problems: list[GraphProblem] = []
    for label, path in paths.items():
        try:
            docs[label] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            problems.append(GraphProblem("invalid_json", label, type(exc).__name__))
    try:
        source_ids = load_source_ids(base / "sources.json")
        restricted = load_restricted_source_ids(base / "sources.json")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        problems.append(GraphProblem("invalid_json", "sources.json", type(exc).__name__))
        source_ids, restricted = frozenset(), frozenset()
    if problems:
        raise GraphValidationError(problems)
    return build_knowledge_graph(docs[NODES_FILE], docs[EDGES_FILE], source_ids=source_ids,
                                 restricted_sources=restricted)


_cache: KnowledgeGraph | None = None
_cache_lock = threading.Lock()


def get_knowledge_graph() -> KnowledgeGraph:
    """Lazily loaded graph. Only a successfully loaded, non-empty-status graph is cached."""
    global _cache
    with _cache_lock:
        if _cache is not None:
            return _cache
        graph = load_knowledge_graph()
        if graph.status == "ok":
            _cache = graph
        return graph


def reload_knowledge_graph() -> KnowledgeGraph:
    global _cache
    with _cache_lock:
        _cache = None
    return get_knowledge_graph()
