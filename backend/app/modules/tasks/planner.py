"""Deterministic repair plan proposal (Spec 09, Requirement 1). No LLM call.

Templates are keyed by department. Graph references are attached only when the
corresponding inspection or repair action node exists in the curated graph; a
step with no curated action carries no reference rather than an invented one.
The output is a proposal: hypotheses are unverified, repair steps are
conditional on inspection findings, and nothing here authorizes physical work.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Sequence

from app.modules.tasks.dag import Step, parse_steps

RULES_VERSION = "2026.12-p1"
PROPOSAL_NOTE = (
    "Proposed plan built from templates, the incident's complaints and curated graph relationships. Root cause "
    "hypotheses are unverified; repair steps are conditional on inspection findings. Physical work starts only "
    "after an authorized supervisor or administrator approves the plan."
)
DOMAIN_ORDER = ("electricity", "water_supply", "drainage", "streetlights", "roads")


@dataclass(frozen=True)
class Template:
    key: str
    department: str
    task_type: str
    title: str
    description: str
    graph_node: str | None
    conditional: bool = False
    requires_before: bool = False
    requires_after: bool = False


SAFETY = Template(
    "safety_electrical", "electricity", "safety", "Assess electrical safety in the affected area",
    "Check for water contact with electrical equipment, exposed or damaged cables and energized poles near the "
    "reported locations. Isolate supply or cordon off the area if a hazard is found. Do not wait for other tasks.",
    "inspection_action:electrical_safety_inspection", requires_after=True)

INSPECTIONS = {
    "water_supply": Template(
        "inspect_water", "water_supply", "inspection", "Inspect suspected underground water leakage",
        "Survey the reported area for a water main leak (pressure, surfacing water, valve checks). Record whether "
        "a leak is confirmed; the hypothesis is unverified until this inspection.",
        "inspection_action:leak_detection_survey"),
    "drainage": Template(
        "inspect_drainage", "drainage", "inspection", "Inspect drains for obstruction and waterlogging",
        "Survey roadside and storm drains near the reports for silt, debris or blockage and record findings.",
        "inspection_action:drainage_system_survey"),
    "roads": Template(
        "inspect_roads", "roads", "inspection", "Inspect pavement damage and subgrade condition",
        "Record the extent of potholes, depressions or cracking and any sign of wet or weakened subgrade.", None),
    "streetlights": Template(
        "inspect_streetlights", "streetlights", "inspection", "Field-test affected streetlights",
        "Test luminaires and supply at the reported poles and record faults.", "inspection_action:luminaire_field_testing"),
}

REPAIRS = {
    "water_supply": Template(
        "repair_water", "water_supply", "repair", "Repair confirmed leakage if required",
        "If the inspection confirms a leak, isolate and repair the main, then restore and disinfect supply per the "
        "department procedure. Cancel as not required if no leak is found.",
        "repair_action:isolate_and_repair_water_main", conditional=True, requires_before=True, requires_after=True),
    "drainage": Template(
        "repair_drainage", "drainage", "repair", "Clear and restore drainage if required",
        "If the inspection finds obstruction, desilt and clear the drains so water no longer stands on the road.",
        "repair_action:desilt_and_clear_drains", conditional=True, requires_before=True, requires_after=True),
    "electricity": Template(
        "repair_electrical", "electricity", "repair", "Make electrical equipment safe if required",
        "If the safety assessment finds damage or water exposure, insulate and protect cables or raise and seal "
        "equipment before other work proceeds nearby.",
        "repair_action:insulate_and_protect_cables", conditional=True, requires_before=True, requires_after=True),
    "streetlights": Template(
        "repair_streetlights", "streetlights", "repair", "Restore streetlight operation if required",
        "Repair or replace faulty luminaires found in field testing.", None,
        conditional=True, requires_before=True, requires_after=True),
    "roads": Template(
        "repair_roads", "roads", "repair", "Restore damaged pavement after prerequisites",
        "Patch potholes and seal cracks after any underground leak and drainage work is complete, so the new "
        "surface is not undermined. Improve pavement drainage where the inspection shows standing water.",
        "repair_action:patch_potholes_and_seal_cracks", conditional=True, requires_before=True, requires_after=True),
}

SAFETY_NODES = {"consequence:electrical_shock_hazard", "failure_mechanism:water_contact_with_electrical_equipment",
                "failure_mechanism:insulation_damage"}


def _graph_refs(graph: Any, node_id: str | None) -> list[dict[str, Any]]:
    """REQUIRES edges into the action node and MITIGATES edges out of it, with their document evidence."""
    if graph is None or node_id is None or node_id not in getattr(graph, "nodes", {}):
        return []
    refs: list[dict[str, Any]] = []
    for edge in graph.edges.values():
        if not ((edge.type == "REQUIRES" and edge.target == node_id) or
                (edge.type == "MITIGATES" and edge.source == node_id)):
            continue
        ev = edge.evidence
        source_id = getattr(ev, "source_id", None)
        if source_id is None:
            continue  # only document-backed edges are cited
        refs.append({"kind": "graph_edge", "ref": edge.id, "source_id": source_id,
                     "page_start": getattr(ev, "page_start", None), "page_end": getattr(ev, "page_end", None),
                     "label": f"{edge.type}: {edge.explanation}"[:200]})
    return sorted(refs, key=lambda r: r["ref"])[:6]


def _step(t: Template, *, band: str, depends: Iterable[tuple[str, str]], graph: Any,
          extra_refs: Sequence[dict[str, Any]] = ()) -> dict[str, Any]:
    return {
        "key": t.key, "department": t.department, "task_type": t.task_type, "title": t.title,
        "description": t.description, "mandatory": True, "safety": t.task_type == "safety",
        "conditional": t.conditional, "priority_band": "critical" if t.task_type == "safety" else band,
        "requires_before": t.requires_before, "requires_after": t.requires_after,
        "depends_on": [{"key": k, "kind": kind} for k, kind in depends],
        "source_refs": [*_graph_refs(graph, t.graph_node), *extra_refs],
    }


def _intelligence_signals(row: Any) -> dict[str, Any]:
    if row is None:
        return {"available": False}
    priority = row.priority or {}
    risks = (row.risks or {}).get("items", []) + (row.risks or {}).get("candidates", [])
    nodes = set((row.graph_paths or {}).get("nodes", {}).keys())
    return {
        "available": True, "version": row.version, "status": row.status,
        "override": bool(priority.get("override")),
        "critical_risk": any((r.get("severity") or r.get("severity_cap")) == "critical" for r in risks),
        "electrical_nodes": sorted(nodes & SAFETY_NODES),
        "hypotheses": [{"title": h.get("title", ""), "verification_status": "unverified_hypothesis",
                        "evidence_strength": h.get("evidence_strength")} for h in (row.hypotheses or [])][:3],
        "risks": [{"consequence": r.get("consequence") or r.get("consequence_label"),
                   "severity": r.get("severity") or r.get("severity_cap")} for r in risks][:5],
    }


def propose_steps(*, domains: Sequence[str], band: str | None, intelligence: Any = None, graph: Any = None,
                  observed: Sequence[dict[str, Any]] = ()) -> tuple[list[Step], dict[str, Any]]:
    """Build the proposal and its basis. Raises PlanValidationError only on a template bug."""
    present = [d for d in DOMAIN_ORDER if d in set(domains)]
    band = band if band in ("critical", "high", "moderate", "low") else "moderate"
    signals = _intelligence_signals(intelligence)
    water_side = bool({"water_supply", "drainage"} & set(present))
    power_side = bool({"electricity", "streetlights"} & set(present))
    needs_safety = ("electricity" in present or (water_side and power_side) or signals.get("override", False)
                    or signals.get("critical_risk", False) or bool(signals.get("electrical_nodes")))
    intel_ref = ([{"kind": "intelligence", "ref": f"intelligence:v{signals['version']}",
                   "label": "Advisory incident intelligence (unverified hypotheses)"}]
                 if signals.get("available") and signals.get("status") == "complete" else [])

    steps: list[dict[str, Any]] = []
    safety_dep: list[tuple[str, str]] = []
    if needs_safety:
        steps.append(_step(SAFETY, band=band, depends=(), graph=graph, extra_refs=intel_ref))
        safety_dep = [(SAFETY.key, "mandatory")]
    repairs: list[str] = []
    for domain in present:
        if domain == "electricity":
            r = REPAIRS["electricity"]
            steps.append(_step(r, band=band, depends=[(SAFETY.key, "mandatory")], graph=graph))
            repairs.append(r.key)
            continue
        insp = INSPECTIONS[domain]
        steps.append(_step(insp, band=band, depends=(), graph=graph, extra_refs=intel_ref))
        if domain == "roads":
            continue  # road restoration is added last, after subsurface work
        r = REPAIRS[domain]
        steps.append(_step(r, band=band, depends=[(insp.key, "mandatory"), *safety_dep], graph=graph))
        repairs.append(r.key)
    if "roads" in present:
        r = REPAIRS["roads"]
        deps = [(INSPECTIONS["roads"].key, "mandatory"), *safety_dep]
        deps += [(k, "mandatory") for k in ("repair_water", "repair_drainage") if k in repairs]
        steps.append(_step(r, band=band, depends=deps, graph=graph))
        repairs.append(r.key)
    primary = present[-1] if "roads" in present else (present[0] if present else "roads")
    verify_deps = [(k, "mandatory") for k in repairs] or [(s["key"], "mandatory") for s in steps]
    if needs_safety and (SAFETY.key, "mandatory") not in verify_deps:
        verify_deps.append((SAFETY.key, "mandatory"))
    steps.append({
        "key": "verify_completion", "department": primary, "task_type": "verification",
        "title": "Verify repair completion before closure",
        "description": "An authorized supervisor reviews the before and after evidence and work notes of every "
                       "mandatory task. Photos, GPS and AI comparison are not proof that a repair is complete.",
        "mandatory": True, "safety": False, "conditional": False, "priority_band": band,
        "requires_before": False, "requires_after": False,
        "depends_on": [{"key": k, "kind": kind} for k, kind in verify_deps], "source_refs": [],
    })
    parsed = parse_steps(steps)
    basis = {
        "rules_version": RULES_VERSION, "note": PROPOSAL_NOTE, "observed": list(observed)[:20],
        "intelligence": signals, "safety_step_reason": (
            "electricity domain" if "electricity" in present else
            "water and power infrastructure in the same incident" if water_side and power_side else
            "intelligence safety override or critical conditional risk" if needs_safety else None),
        "graph_version": getattr(graph, "graph_version", None),
    }
    return parsed, basis
