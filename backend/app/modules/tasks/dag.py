"""Repair plan steps and dependency DAG validation (Spec 09, Requirement 2). Pure, no I/O.

Rules:
- step keys are unique; dependencies reference known keys and never the step itself;
- the dependency graph is acyclic (NetworkX);
- a safety step never has a mandatory dependency on a non-safety step, so urgent
  safety work is not blocked by routine repair;
- a step's stage is the length of its longest prerequisite chain, so steps with
  the same stage and no path between them can run in parallel.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Literal, Mapping, Sequence

import networkx as nx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

DEPARTMENT_CODES = ("roads", "water_supply", "drainage", "streetlights", "electricity")
StepType = Literal["inspection", "safety", "repair", "verification"]
Band = Literal["critical", "high", "moderate", "low"]
MAX_STEPS = 20


class Dependency(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=48, pattern=r"^[a-z0-9_]+$")
    kind: Literal["mandatory", "advisory"] = "mandatory"


class SourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["graph_edge", "intelligence"]
    ref: str = Field(min_length=1, max_length=80)
    source_id: str | None = Field(default=None, max_length=80)
    page_start: int | None = None
    page_end: int | None = None
    label: str | None = Field(default=None, max_length=200)


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=48, pattern=r"^[a-z0-9_]+$")
    department: Literal["roads", "water_supply", "drainage", "streetlights", "electricity"]
    task_type: StepType
    title: str = Field(min_length=3, max_length=160)
    description: str = Field(default="", max_length=2000)
    mandatory: bool = True
    safety: bool = False
    conditional: bool = False
    priority_band: Band = "moderate"
    requires_before: bool = False
    requires_after: bool = False
    depends_on: list[Dependency] = Field(default_factory=list, max_length=MAX_STEPS)
    source_refs: list[SourceRef] = Field(default_factory=list, max_length=12)


@dataclass(frozen=True)
class PlanProblem:
    code: str
    ref: str
    message: str


class PlanValidationError(ValueError):
    def __init__(self, problems: Iterable[PlanProblem]) -> None:
        self.problems = list(problems)
        super().__init__("; ".join(f"{p.code}:{p.ref}" for p in self.problems))


def parse_steps(raw: Sequence[Mapping[str, object]]) -> list[Step]:
    """Pydantic validation; raises PlanValidationError with readable problems."""
    if not isinstance(raw, (list, tuple)) or not raw:
        raise PlanValidationError([PlanProblem("empty_plan", "steps", "A plan needs at least one step.")])
    if len(raw) > MAX_STEPS:
        raise PlanValidationError([PlanProblem("too_many_steps", "steps", f"At most {MAX_STEPS} steps.")])
    steps: list[Step] = []
    problems: list[PlanProblem] = []
    for i, item in enumerate(raw):
        try:
            steps.append(Step.model_validate(item))
        except ValidationError as exc:
            first = exc.errors()[0]
            loc = ".".join(str(p) for p in first.get("loc", ()))
            problems.append(PlanProblem("invalid_step", f"steps[{i}].{loc}", first.get("msg", "invalid")))
    if problems:
        raise PlanValidationError(problems)
    validate_steps(steps)
    return steps


def build_graph(steps: Sequence[Step]) -> nx.DiGraph:
    """Edge prerequisite -> dependent, attribute `kind`."""
    g = nx.DiGraph()
    for s in steps:
        g.add_node(s.key)
    for s in steps:
        for d in s.depends_on:
            g.add_edge(d.key, s.key, kind=d.kind)
    return g


def validate_steps(steps: Sequence[Step]) -> None:
    problems: list[PlanProblem] = []
    by_key: dict[str, Step] = {}
    for s in steps:
        if s.key in by_key:
            problems.append(PlanProblem("duplicate_step", s.key, "Step keys must be unique."))
        by_key[s.key] = s
    for s in steps:
        seen: set[str] = set()
        for d in s.depends_on:
            if d.key == s.key:
                problems.append(PlanProblem("self_dependency", s.key, "A step cannot depend on itself."))
            elif d.key not in by_key:
                problems.append(PlanProblem("unknown_dependency", f"{s.key}->{d.key}", "Unknown prerequisite step."))
            if d.key in seen:
                problems.append(PlanProblem("duplicate_dependency", f"{s.key}->{d.key}", "Listed twice."))
            seen.add(d.key)
            prereq = by_key.get(d.key)
            if s.safety and d.kind == "mandatory" and prereq is not None and not prereq.safety:
                problems.append(PlanProblem(
                    "safety_blocked", f"{s.key}->{d.key}",
                    "A safety step cannot have a mandatory dependency on a non-safety step."))
    if not problems:
        g = build_graph(steps)
        if not nx.is_directed_acyclic_graph(g):
            cycle = nx.find_cycle(g)
            problems.append(PlanProblem("cycle", "->".join(u for u, _ in cycle),
                                        "Dependencies must not form a cycle."))
    if problems:
        raise PlanValidationError(problems)


def stages(steps: Sequence[Step]) -> dict[str, int]:
    """Longest prerequisite chain length per step (0 = can start first). Requires a valid DAG."""
    g = build_graph(steps)
    result: dict[str, int] = {}
    for node in nx.topological_sort(g):
        preds = list(g.predecessors(node))
        result[node] = 1 + max(result[p] for p in preds) if preds else 0
    return result


def edge_stages(nodes: Iterable[str], edges: Iterable[tuple[str, str]]) -> dict[str, int]:
    """Same as `stages` for stored tasks (ids as nodes)."""
    g = nx.DiGraph()
    g.add_nodes_from(nodes)
    g.add_edges_from(edges)
    result: dict[str, int] = {}
    for node in nx.topological_sort(g):
        preds = list(g.predecessors(node))
        result[node] = 1 + max(result[p] for p in preds) if preds else 0
    return result


def prerequisite_satisfied(status: str, cancellation_kind: str | None) -> bool:
    """A mandatory prerequisite is satisfied when completed, or cancelled as not required."""
    return status == "completed" or (status == "cancelled" and cancellation_kind == "not_required")
