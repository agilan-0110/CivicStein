"""Hypothesis properties for repair plan DAGs and the deterministic planner (Spec 09 design, properties 1-3)."""

from __future__ import annotations

import networkx as nx
from hypothesis import given, settings
from hypothesis import strategies as st

from app.modules.tasks import dag
from app.modules.tasks.planner import propose_steps

DEPTS = list(dag.DEPARTMENT_CODES)


@st.composite
def raw_plans(draw):
    n = draw(st.integers(1, 8))
    keys = [f"s{i}" for i in range(n)]
    steps = []
    for k in keys:
        deps = draw(st.lists(st.tuples(st.sampled_from(keys), st.sampled_from(["mandatory", "advisory"])),
                             max_size=3, unique_by=lambda d: d[0]))
        safety = draw(st.booleans())
        steps.append({"key": k, "department": draw(st.sampled_from(DEPTS)),
                      "task_type": "safety" if safety else draw(st.sampled_from(["inspection", "repair"])),
                      "title": f"Step {k}", "safety": safety,
                      "depends_on": [{"key": d, "kind": kind} for d, kind in deps]})
    return steps


@settings(max_examples=200, deadline=None)
@given(raw_plans())
def test_property_accepted_plans_are_acyclic_and_never_block_safety(raw):
    """Property 1 (DAG validation) and Property 2 (safety never blocked by routine work)."""
    g = nx.DiGraph()
    g.add_nodes_from(s["key"] for s in raw)
    g.add_edges_from((d["key"], s["key"]) for s in raw for d in s["depends_on"])
    expected_ok = nx.is_directed_acyclic_graph(g) and not any(
        s["safety"] and d["kind"] == "mandatory" and not next(x for x in raw if x["key"] == d["key"])["safety"]
        for s in raw for d in s["depends_on"])
    try:
        steps = dag.parse_steps(raw)
    except dag.PlanValidationError:
        assert not expected_ok
        return
    assert expected_ok
    stages = dag.stages(steps)
    for s in steps:
        for d in s.depends_on:
            assert stages[s.key] > stages[d.key]  # prerequisites always run in an earlier stage


@settings(max_examples=100, deadline=None)
@given(st.lists(st.sampled_from(DEPTS), min_size=1, max_size=5, unique=True), st.booleans())
def test_property_planner_output_is_valid_and_orders_subsurface_work_first(domains, override):
    class Intel:  # minimal stand-in for a stored intelligence row
        version, status = 1, "complete"
        priority = {"override": {"message": "x"}} if override else {}
        risks, graph_paths, hypotheses = {}, {}, []

    steps, basis = propose_steps(domains=domains, band="high", intelligence=Intel())
    by_key = {s.key: s for s in steps}
    assert steps[-1].key == "verify_completion" and steps[-1].task_type == "verification"
    for s in steps:
        if s.safety:
            assert not s.depends_on  # urgent safety work starts immediately
        assert s.department in domains or s.key in ("safety_electrical", "verify_completion")
    if "roads" in domains:
        road_deps = {d.key for d in by_key["repair_roads"].depends_on}
        assert {k for k in ("repair_water", "repair_drainage") if k in by_key} <= road_deps
    repairs = {s.key for s in steps if s.task_type == "repair"}
    assert repairs <= {d.key for d in by_key["verify_completion"].depends_on}
    assert ("safety_electrical" in by_key) == (override or "electricity" in domains or (
        bool({"water_supply", "drainage"} & set(domains)) and bool({"electricity", "streetlights"} & set(domains))))
    assert basis["rules_version"] == "2026.12-p1"


def test_prerequisite_satisfaction_rule():
    """Property 3 basis: only completion, or cancellation as not required, satisfies a mandatory prerequisite."""
    for status in ("pending", "assigned", "blocked", "acknowledged", "in_progress", "awaiting_verification",
                   "rejected"):
        assert not dag.prerequisite_satisfied(status, None)
    assert dag.prerequisite_satisfied("completed", None)
    assert dag.prerequisite_satisfied("cancelled", "not_required")
    assert not dag.prerequisite_satisfied("cancelled", "invalid")
