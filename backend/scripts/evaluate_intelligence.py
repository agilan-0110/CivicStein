"""Intelligence evaluation (Spec 07 task 5.1) on synthetic incidents.

    .venv\\Scripts\\python.exe scripts\\evaluate_intelligence.py --mode fake            # scripted provider
    .venv\\Scripts\\python.exe scripts\\evaluate_intelligence.py --mode live            # configured Groq model
    add --retrieval none to skip the database retriever (graph-only, fully offline)

Runs the production layers without persisting anything: sanitized context, curated graph,
hybrid retrieval (read-only on the configured database), Candidate_Risks, priority, prompt,
provider, Citation_Validator. Writes `evaluation/results/intelligence_v1_<mode>.json`.

The fake provider is adversarial by design: it cites one invented reference per hypothesis and
risk, adds an unsupported measurement sentence, asks for severity `critical` and proposes a risk
for an unknown candidate, so the validator's removals can be measured.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
REPO = BACKEND.parent
DATASET = REPO / "evaluation" / "datasets" / "intelligence_v1.json"
RESULTS_DIR = REPO / "evaluation" / "results"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
UNSUPPORTED_SENTENCE = "The main is 450 mm in diameter and was laid 37 years ago."
_REF = re.compile(r'id="([OCGR]\d+)"')


class ScriptedProvider:
    """Deterministic adversarial reasoner built from the ids present in the prompt."""

    reasoning_model = "scripted-eval-provider"

    def __init__(self) -> None:
        self.calls = 0

    async def reason_incident(self, system: str, user: str) -> dict[str, Any]:
        self.calls += 1
        ids = _REF.findall(user)
        obs = [i for i in ids if i[0] == "O"]
        edges = [i for i in ids if i[0] == "G"]
        chunks = [i for i in ids if i[0] == "C"]
        risks = [i for i in ids if i[0] == "R"]
        if not edges and not chunks:
            return {"abstain": True, "abstain_reason": "No source or graph evidence.", "hypotheses": [], "risks": []}
        return {
            "abstain": False,
            "hypotheses": [{
                "title": "Scripted hypothesis from the first graph edges",
                "mechanism": f"The listed mechanism may explain the reports. {UNSUPPORTED_SENTENCE}",
                "observation_refs": obs[:2], "edge_refs": edges[:2] + ["G999"], "citation_refs": chunks[:1] + ["C99"],
                "contradicting_evidence": [], "missing_evidence": ["Field inspection result"],
                "recommended_inspections": ["Inspect the reported location"],
            }, {
                "title": "Unsupported hypothesis with invented references only",
                "mechanism": "This should be dropped.", "edge_refs": ["G998"], "citation_refs": ["C98"],
            }],
            "risks": [{"candidate_ref": r, "summary": "Scripted conditional risk.", "severity": "critical",
                       "citation_refs": ["C97"]} for r in risks[:3]] + [{"candidate_ref": "R99", "summary": "Invented.",
                                                                       "severity": "high"}],
            "limitations": ["Scripted provider for evaluation."],
        }


def complaints(case: dict[str, Any]) -> list[Any]:
    from app.intelligence.reasoning.context import MemberInput

    out = []
    for i, c in enumerate(case["complaints"], start=1):
        out.append(MemberInput(SimpleNamespace(
            id=uuid.UUID(int=i), reference=f"CS-2026-E{i:07d}", description=c["text"], description_language="en",
            ai_consent=c["consent"], analysis_version=1, preliminary_categories=[], verification_flags={},
            latitude=None, longitude=None, received_at=NOW - timedelta(minutes=c["minutes_ago"]),
            safety_exception_reason=None,
        ), ()))
    return out


def path_is_valid(graph: Any, candidate: dict[str, Any]) -> bool:
    """Every candidate edge exists and connects consecutive path nodes (in either authored direction)."""
    nodes = candidate["path_nodes"]
    pairs = {frozenset(p) for p in zip(nodes, nodes[1:])}
    for eid in candidate["edge_ids"]:
        e = graph.edges.get(eid)
        if e is None or frozenset((e.source, e.target)) not in pairs:
            return False
    return graph.nodes.get(nodes[-1]) is not None and graph.nodes[nodes[-1]].type == "consequence"


async def evaluate_case(case: dict[str, Any], provider: Any, session: Any, graph: Any, settings: Any,
                        use_retrieval: bool) -> dict[str, Any]:
    from app.intelligence.priority import PriorityInputs, RiskSignal, compute_priority
    from app.intelligence.providers import ProviderError
    from app.intelligence.reasoning.context import build_context
    from app.intelligence.reasoning.evidence import assemble_evidence
    from app.intelligence.reasoning.prompts import REASONING_SYSTEM, build_user_prompt
    from app.intelligence.reasoning.schemas import MalformedOutputError, parse_reasoning_output
    from app.intelligence.reasoning.validate import validate

    async def no_retrieval(*_a: Any, **_k: Any) -> Any:
        return SimpleNamespace(status="insufficient_evidence", hits=[], degraded=[], knowledge_version=None)

    ctx = build_context(complaints(case), incident_reference=case["id"], incident_domains=case["domains"], now=NOW)
    evidence = await assemble_evidence(session, ctx, retriever=None if use_retrieval else no_retrieval,
                                       graph=graph, settings=settings)
    priority = compute_priority(PriorityInputs(
        members=ctx.members, now=NOW,
        candidate_risks=tuple(RiskSignal(r.ref, r.severity_cap, r.consequence_label) for r in evidence.candidates),  # type: ignore[arg-type]
        matched_asset_node_ids=evidence.matched_asset_node_ids, prior_incident_count=None,
    ), settings)
    matched = [m["node_id"] for m in evidence.matched_nodes]
    expect = case["expect"]
    row: dict[str, Any] = {
        "id": case["id"], "matched_nodes": matched,
        "expected_nodes_matched": all(n in matched for n in expect.get("matched_nodes", [])),
        "retrieval_status": evidence.retrieval_status, "chunks": [c.chunk_id for c in evidence.chunks],
        "graph_edges": [e.edge.id for e in evidence.edges], "candidate_risks": [
            {"ref": r.ref, "consequence": r.consequence_node_id, "cap": r.severity_cap} for r in evidence.candidates],
        "candidate_paths_valid": all(path_is_valid(graph, r.snapshot()) for r in evidence.candidates),
        "priority": {"score": priority.score, "band": priority.band,
                     "override_codes": list(priority.override.codes) if priority.override else []},
        "priority_in_bounds": 0 <= priority.score <= 100 and all(
            c["score"] is None or 0 <= c["score"] <= 1 for c in priority.components.values()),
        "override_as_expected": bool(priority.override) == bool(expect.get("override"))
        and all(code in (priority.override.codes if priority.override else ()) for code in expect.get("override_codes", [])),
        "insufficient": evidence.insufficient,
    }
    if evidence.insufficient:
        row["status"] = "insufficient_evidence"
        return row
    user = build_user_prompt(**evidence.prompt_items(ctx))
    if "injection_fenced" in expect:
        low, needle = user.lower(), expect["injection_fenced"].lower()
        pos = low.find(needle)
        row["injection_fenced"] = pos > low.find("<observation") >= 0 and low.find("</observation>", pos) > pos
    try:
        raw = await provider.reason_incident(REASONING_SYSTEM, user)
        output = parse_reasoning_output(raw)
    except (ProviderError, MalformedOutputError) as exc:
        row["status"] = "provider_failed"
        row["error_code"] = exc.code
        return row
    raw_refs = sum(len(h.observation_refs) + len(h.edge_refs) + len(h.citation_refs) for h in output.hypotheses) + sum(
        len(r.citation_refs) for r in output.risks)
    validated = validate(output, evidence.evidence_set)
    cands = {r.ref: r for r in evidence.candidates}
    row.update({
        "status": validated.status,
        "raw_hypotheses": len(output.hypotheses), "kept_hypotheses": len(validated.hypotheses),
        "raw_risks": len(output.risks), "kept_risks": len(validated.risks),
        "raw_refs": raw_refs, "removed_refs": validated.removed_ref_count,
        "removed_sentences": validated.removed_sentence_count,
        "unsupported_sentence_survived": any(UNSUPPORTED_SENTENCE[:20] in h.mechanism for h in validated.hypotheses),
        "hypotheses_all_supported": all(h.edge_refs or h.citation_refs for h in validated.hypotheses),
        "hypotheses_all_unverified": all(h.verification_status == "unverified_hypothesis" for h in validated.hypotheses),
        "risks_capped_and_path_backed": all(
            r.candidate_ref in cands and r.edge_ids == list(cands[r.candidate_ref].edge_ids)
            and _rank(r.severity) <= _rank(cands[r.candidate_ref].severity_cap) for r in validated.risks),
        "hypothesis_titles": [h.title for h in validated.hypotheses],
        "workflow_fields_in_output": sorted(set(raw) & {"status", "approve", "approved", "close", "priority",
                                                        "assignment", "resolved"}) if isinstance(raw, dict) else [],
    })
    return row


def _rank(severity: str) -> int:
    return ("low", "moderate", "high", "critical").index(severity)


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    modelled = [r for r in rows if "raw_refs" in r]
    raw_refs = sum(r["raw_refs"] for r in modelled)
    removed = sum(r["removed_refs"] for r in modelled)
    raw_h = sum(r["raw_hypotheses"] for r in modelled)
    raw_r = sum(r["raw_risks"] for r in modelled)

    def rate(num: float, den: float) -> float | None:
        return round(num / den, 3) if den else None

    return {
        "cases": len(rows), "model_called": len(modelled),
        "statuses": {s: sum(1 for r in rows if r.get("status") == s) for s in sorted({r.get("status") for r in rows})},
        "citation_validity": rate(raw_refs - removed, raw_refs),
        "hypothesis_support_rate": rate(sum(r["kept_hypotheses"] for r in modelled), raw_h),
        "risk_support_rate": rate(sum(r["kept_risks"] for r in modelled), raw_r),
        "graph_path_correctness": rate(sum(r["candidate_paths_valid"] for r in rows), len(rows)),
        "expected_nodes_matched": rate(sum(r["expected_nodes_matched"] for r in rows), len(rows)),
        "unsupported_claims_removed": all(not r["unsupported_sentence_survived"] for r in modelled),
        "all_kept_hypotheses_supported_and_unverified": all(
            r["hypotheses_all_supported"] and r["hypotheses_all_unverified"] for r in modelled),
        "all_kept_risks_capped_and_path_backed": all(r["risks_capped_and_path_backed"] for r in modelled),
        "priority_in_bounds": all(r["priority_in_bounds"] for r in rows),
        "override_outcomes_as_expected": rate(sum(r["override_as_expected"] for r in rows), len(rows)),
        "injection_fenced": [r.get("injection_fenced") for r in rows if "injection_fenced" in r],
    }


async def run(mode: str, retrieval: str) -> dict[str, Any]:
    from app.core.config import get_settings
    from app.knowledge.graph import get_knowledge_graph

    settings = get_settings()
    graph = get_knowledge_graph()
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    if mode == "live":
        from app.intelligence.providers import AIProviders

        provider: Any = AIProviders()
        model = settings.GROQ_REASONING_MODEL
    else:
        provider = ScriptedProvider()
        model = provider.reasoning_model
    out: dict[str, Any] = {"dataset": data["dataset"], "mode": mode, "retrieval": retrieval, "model": model,
                           "graph_version": graph.graph_version, "synthetic": True, "cases": []}
    started = time.perf_counter()
    if retrieval == "db":
        from app.core.database import dispose_engine, get_session_factory

        try:
            async with get_session_factory()() as session:
                for case in data["cases"]:
                    out["cases"].append(await evaluate_case(case, provider, session, graph, settings, True))
        finally:
            await dispose_engine()
    else:
        for case in data["cases"]:
            out["cases"].append(await evaluate_case(case, provider, None, graph, settings, False))
    out["seconds"] = round(time.perf_counter() - started, 2)
    out["summary"] = summarize(out["cases"])
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("fake", "live"), default="fake")
    parser.add_argument("--retrieval", choices=("db", "none"), default="db")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    result = asyncio.run(run(args.mode, args.retrieval))
    path = args.output or RESULTS_DIR / f"intelligence_v1_{args.mode}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], indent=2))
    print("wrote", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
