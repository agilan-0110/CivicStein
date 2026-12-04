"""Citation_Validator and wording guards for incident reasoning (pure, deterministic).

Every reference in model output is checked against the Evidence_Set given to the model for that run.
Invalid refs are removed and counted, unsupported hypotheses and risks are dropped, risk severity is
capped by rule, graph paths always come from the Candidate_Risk, and unsupported measurements,
dates and probabilities are stripped from stored text.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TypedDict

from app.intelligence.reasoning.risk_rules import cap_severity
from app.intelligence.reasoning.schemas import (
    HypothesisOut,
    ReasoningOutput,
    RiskOut,
    StoredHypothesis,
    StoredRef,
    StoredRisk,
    ValidatedOutput,
)

CONDITIONAL_PREFIX = "May be contributing, subject to field inspection: "
FIELD_STAFF_PREFIX = "For authorized field staff: "
SOURCE_SUPPORTED = "source_supported"


# --------------------------------------------------------------------------- evidence types


class EdgeRef(TypedDict):
    """Minimal view of a Spec 06 graph edge needed for validation."""

    edge_id: str
    verification_status: str


class CandidateRiskRef(TypedDict, total=False):
    """Minimal view of a deterministic Candidate_Risk (built in evidence.py)."""

    consequence_node_id: str
    consequence_label: str
    affected_asset_ids: list[str]
    edge_ids: list[str]
    conditions: list[str]
    chunk_ids: list[str]
    severity_cap: str
    uncertainty: str
    template_summary: str
    template_action: str


@dataclass(frozen=True)
class EvidenceSet:
    """Citation ids shown to the model mapped to their underlying ids.

    observations: O-id -> complaint reference; chunks: C-id -> chunk id;
    edges: G-id -> EdgeRef; candidates: R-id -> CandidateRiskRef;
    evidence_text: concatenated text the model saw, used to decide which measurements are supported.
    """

    observations: Mapping[str, str] = field(default_factory=dict)
    chunks: Mapping[str, str] = field(default_factory=dict)
    edges: Mapping[str, EdgeRef] = field(default_factory=dict)
    candidates: Mapping[str, CandidateRiskRef] = field(default_factory=dict)
    evidence_text: str = ""


# --------------------------------------------------------------------------- wording guards

_UNITS = (
    r"mm|cm|km|kPa|kV|psi|bar|m|V|A|%|percent|"
    r"litres?|liters?|l/s|L/s|metres?|meters?|"
    r"years?|yrs?|months?|weeks?|days?|hours?|hrs?|minutes?|mins?"
)
_MONTHS = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
_MEASURE = re.compile(
    r"(?<![\w.])\d+(?:[.,]\d+)?\s*(?:" + _UNITS + r")(?![A-Za-z0-9])"
    r"|\b\d{4}-\d{1,2}-\d{1,2}\b"
    r"|\b\d{1,2}/\d{1,2}/\d{2,4}\b"
    r"|\b\d{1,2}(?:st|nd|rd|th)?\s+" + _MONTHS + r"(?:\s+\d{4})?"
    r"|\b" + _MONTHS + r"\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?\b"
    r"|\b(?:19|20)\d{2}\b"
)
# Forecast language never belongs in risk fields, even when the evidence mentions it (Req 4.5).
_FORECAST = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:%|percent)|\bprobabilit|\bprobable\b|\blikelihood\b|\bodds\b|\bchance of\b"
    r"|\b(?:within|in|after)\s+(?:\d+|a|an|one|two|three|few|several)\s+"
    r"(?:minutes?|hours?|days?|weeks?|months?|years?)\b",
    re.IGNORECASE,
)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _norm_measure(text: str) -> str:
    return re.sub(r"\s+", "", text).replace(",", ".").lower()


def measurements(text: str) -> set[str]:
    """Normalized measurement, percentage and date strings found in text."""
    return {_norm_measure(m.group(0)) for m in _MEASURE.finditer(text)}


def _sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_SPLIT.split(text.strip()) if s]


def strip_unsupported_measurements(text: str, evidence_text: str) -> tuple[str, int]:
    """Remove sentences with a measurement, percentage or date not present in the evidence text.

    Returns the cleaned text and the number of sentences removed.
    """
    supported = measurements(evidence_text)
    kept: list[str] = []
    removed = 0
    for sentence in _sentences(text):
        if measurements(sentence) - supported:
            removed += 1
        else:
            kept.append(sentence)
    return " ".join(kept), removed


def strip_forecasts(text: str) -> tuple[str, int]:
    """Remove sentences containing probabilities, percentages or durations-to-failure."""
    kept: list[str] = []
    removed = 0
    for sentence in _sentences(text):
        if _FORECAST.search(sentence):
            removed += 1
        else:
            kept.append(sentence)
    return " ".join(kept), removed


def _prefixed(text: str, prefix: str) -> str:
    """Idempotently start `text` with `prefix` (case-insensitive check, canonical casing kept)."""
    head = prefix.strip()
    body = text.strip()
    if body.casefold().startswith(head.casefold()):
        return head + body[len(head):]
    return (prefix + body).rstrip()


def conditional(mechanism: str) -> str:
    """Prefix a mechanism with conditional wording; applying it twice equals applying it once."""
    return _prefixed(mechanism, CONDITIONAL_PREFIX)


def for_field_staff(action: str) -> str:
    """Phrase an inspection or action as one for authorized field staff only (Req 3.6)."""
    return _prefixed(action, FIELD_STAFF_PREFIX)


# --------------------------------------------------------------------------- evidence strength

_LEVELS = ("weak", "moderate", "strong")


def evidence_strength(n_obs: int, n_chunks: int, n_supported_edges: int, n_contra: int) -> str:
    """Qualitative strength from deterministic counts; any contradiction downgrades one level."""
    if n_obs >= 2 and n_chunks >= 1 and n_supported_edges >= 1 and n_chunks + n_supported_edges >= 3:
        level = 2
    elif n_obs >= 1 and n_chunks + n_supported_edges >= 2:
        level = 1
    else:
        level = 0
    if n_contra > 0:
        level = max(0, level - 1)
    return _LEVELS[level]


# --------------------------------------------------------------------------- validator


@dataclass
class _Counter:
    refs: int = 0
    sentences: int = 0


def _filter_refs(refs: Iterable[str], prefix: str, valid: Mapping[str, object], counter: _Counter) -> list[str]:
    """Keep refs with the field's prefix that exist in the Evidence_Set; dedupe valid refs silently."""
    kept: list[str] = []
    for raw in refs:
        ref = raw.strip()
        if not ref.startswith(prefix) or ref not in valid:
            counter.refs += 1
        elif ref not in kept:
            kept.append(ref)
    return kept


def _clean(text: str, evidence_text: str, counter: _Counter, *, forecast: bool = False) -> str:
    cleaned, n = strip_unsupported_measurements(text, evidence_text)
    counter.sentences += n
    if forecast:
        cleaned, n = strip_forecasts(cleaned)
        counter.sentences += n
    return cleaned


def _clean_list(items: Sequence[str], evidence_text: str, counter: _Counter, *, forecast: bool = False) -> list[str]:
    return [c for c in (_clean(i, evidence_text, counter, forecast=forecast) for i in items) if c]


def _hypothesis(h: HypothesisOut, ev: EvidenceSet, counter: _Counter) -> StoredHypothesis | None:
    obs = _filter_refs(h.observation_refs, "O", ev.observations, counter)
    edges = _filter_refs(h.edge_refs, "G", ev.edges, counter)
    chunks = _filter_refs(h.citation_refs, "C", ev.chunks, counter)
    if not edges and not chunks:
        return None
    text = ev.evidence_text
    contradicting = _clean_list(h.contradicting_evidence, text, counter)
    mechanism = _clean(h.mechanism, text, counter) or "mechanism text withheld because it cited unsupported measurements."
    supported_edges = sum(1 for g in edges if ev.edges[g]["verification_status"] == SOURCE_SUPPORTED)
    return StoredHypothesis(
        title=_clean(h.title, text, counter) or "Untitled hypothesis",
        mechanism=conditional(mechanism),
        observation_refs=[StoredRef(citation_id=o, underlying_id=ev.observations[o]) for o in obs],
        edge_refs=[StoredRef(citation_id=g, underlying_id=ev.edges[g]["edge_id"]) for g in edges],
        citation_refs=[StoredRef(citation_id=c, underlying_id=ev.chunks[c]) for c in chunks],
        contradicting_evidence=contradicting,
        missing_evidence=_clean_list(h.missing_evidence, text, counter),
        recommended_inspections=[for_field_staff(i) for i in _clean_list(h.recommended_inspections, text, counter)],
        evidence_strength=evidence_strength(len(obs), len(chunks), supported_edges, len(contradicting)),
    )


def _risk(r: RiskOut, ref: str, ev: EvidenceSet, counter: _Counter) -> StoredRisk:
    cand = ev.candidates[ref]
    cap = cand.get("severity_cap", "moderate")
    chunk_by_id = {chunk_id: cid for cid, chunk_id in ev.chunks.items()}
    model_chunks = _filter_refs(r.citation_refs, "C", ev.chunks, counter)
    citations = [StoredRef(citation_id=c, underlying_id=ev.chunks[c]) for c in model_chunks]
    seen = {s.underlying_id for s in citations}
    for chunk_id in cand.get("chunk_ids", []):
        if chunk_id not in seen:
            seen.add(chunk_id)
            citations.append(StoredRef(citation_id=chunk_by_id.get(chunk_id), underlying_id=chunk_id))
    text = ev.evidence_text
    summary = _clean(r.summary, text, counter, forecast=True) or _clean(cand.get("template_summary", ""), text, counter, forecast=True)
    action = _clean(r.recommended_action, text, counter, forecast=True) or cand.get("template_action", "")
    uncertainty = cand.get("uncertainty", "high")
    return StoredRisk(
        candidate_ref=ref,
        consequence=(cand.get("consequence_label") or cand.get("consequence_node_id") or ref)[:200],
        affected_infrastructure=list(cand.get("affected_asset_ids", [])),
        edge_ids=list(cand.get("edge_ids", [])),
        triggering_conditions=list(cand.get("conditions", [])),
        citation_refs=citations[:16],
        summary=summary[:400],
        severity=cap_severity(r.severity, cap),
        severity_cap=cap_severity(cap, cap),
        uncertainty=uncertainty if uncertainty in ("moderate", "high") else "high",
        uncertainty_note=_clean(r.uncertainty_note, text, counter, forecast=True)[:300],
        recommended_action=for_field_staff(action)[:300] if action else "",
    )


def validate(output: ReasoningOutput, evidence: EvidenceSet) -> ValidatedOutput:
    """Check every reference against the Evidence_Set and produce the storable result."""
    counter = _Counter()
    limitations: list[str] = []

    hypotheses: list[StoredHypothesis] = []
    unsupported: list[str] = []
    for h in output.hypotheses:
        stored = _hypothesis(h, evidence, counter)
        if stored is None:
            unsupported.append(h.title)
        else:
            hypotheses.append(stored)

    risks: list[StoredRisk] = []
    used: set[str] = set()
    dropped_risks = 0
    for r in output.risks:
        ref = r.candidate_ref.strip()
        if not ref.startswith("R") or ref not in evidence.candidates or ref in used:
            dropped_risks += 1
            continue
        used.add(ref)
        risks.append(_risk(r, ref, evidence, counter))

    abstain_reason = _clean(output.abstain_reason, evidence.evidence_text, counter)
    model_limitations = _clean_list(output.limitations, evidence.evidence_text, counter)

    if output.hypotheses_truncated:
        limitations.append(f"{output.hypotheses_truncated} hypotheses beyond the limit of 3 were discarded.")
    if counter.refs:
        limitations.append(f"{counter.refs} references not present in the provided evidence were removed.")
    for title in unsupported:
        limitations.append(f"unsupported: hypothesis \"{title[:120]}\" was dropped because no valid source or graph reference remained.")
    if dropped_risks:
        limitations.append(f"{dropped_risks} risks without a valid candidate risk reference were dropped.")
    if counter.sentences:
        limitations.append(
            f"{counter.sentences} sentences with unsupported measurements, dates or probabilities were removed."
        )
    limitations.extend(f"Model-noted limitation: {item}" for item in model_limitations)

    return ValidatedOutput(
        abstain=output.abstain,
        abstain_reason=abstain_reason,
        hypotheses=hypotheses,
        risks=risks,
        limitations=limitations,
        removed_ref_count=counter.refs,
        unsupported_hypotheses=unsupported,
        dropped_risk_count=dropped_risks,
        removed_sentence_count=counter.sentences,
    )
