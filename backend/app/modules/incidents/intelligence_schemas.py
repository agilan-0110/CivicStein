"""Staff intelligence API schemas (Spec 07, Requirement 7).

Every response is built from one stored Intelligence_Result. No reporter identity, guest
credentials, evidence paths, media, complaint text or coordinates are included. Hypotheses are
unverified, risks are conditional scenarios and the priority is a heuristic.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.intelligence.priority import HEURISTIC_LABEL
from app.intelligence.reasoning.schemas import RISK_LABEL

HYPOTHESIS_BADGE = "Unverified — field inspection required"
ADVISORY_NOTES = (
    "AI-assisted analysis is advisory and cannot change incident status, approval, assignment or closure.",
    "Hypotheses are unverified until authorized field inspection confirms a cause.",
    RISK_LABEL + ".",
    HEURISTIC_LABEL + ".",
    "Simulated municipal workflow; not an official emergency or government service.",
)

State = Literal["none", "pending", "complete", "insufficient_evidence", "provider_failed", "failed"]


class IntelligenceCounts(BaseModel):
    observations: int = 0
    citations: int = 0
    graph_edges: int = 0
    hypotheses: int = 0
    risks: int = 0
    candidate_risks: int = 0


class HypothesisBrief(BaseModel):
    title: str
    evidence_strength: str


class PrioritySummary(BaseModel):
    score: float | None
    band: str | None
    override: bool
    safety_message: str | None
    label: str = HEURISTIC_LABEL


class IntelligenceSummary(BaseModel):
    incident_reference: str
    state: State
    version: int | None
    latest_version: int
    is_stale: bool = False
    stale_reasons: list[str] = Field(default_factory=list)
    job_status: Literal["queued", "running"] | None = None
    trigger: str | None = None
    generated_at: datetime | None = None
    model_name: str | None = None
    prompt_version: str | None = None
    graph_version: str | None = None
    knowledge_version: str | None = None
    error_code: str | None = None
    counts: IntelligenceCounts = Field(default_factory=IntelligenceCounts)
    top_hypotheses: list[HypothesisBrief] = Field(default_factory=list)
    priority: PrioritySummary | None = None
    limitations: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=lambda: list(ADVISORY_NOTES))


class ResolvedRef(BaseModel):
    citation_id: str | None
    underlying_id: str
    label: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)


class HypothesisRead(BaseModel):
    index: int
    title: str
    mechanism: str
    evidence_strength: str
    verification_status: str
    badge: str = HYPOTHESIS_BADGE
    observation_refs: list[ResolvedRef]
    edge_refs: list[ResolvedRef]
    citation_refs: list[ResolvedRef]
    contradicting_evidence: list[str]
    missing_evidence: list[str]
    recommended_inspections: list[str]


class HypothesesResponse(BaseModel):
    incident_reference: str
    version: int | None
    state: State
    items: list[HypothesisRead]
    notes: list[str] = Field(default_factory=lambda: list(ADVISORY_NOTES))


class RiskRead(BaseModel):
    candidate_ref: str
    selected_by_model: bool
    consequence: str
    affected_infrastructure: list[str]
    edge_ids: list[str]
    triggering_conditions: list[str]
    citation_refs: list[ResolvedRef]
    summary: str
    severity: str
    severity_cap: str
    uncertainty: str
    uncertainty_note: str = ""
    recommended_action: str = ""
    label: str = RISK_LABEL


class RisksResponse(BaseModel):
    incident_reference: str
    version: int | None
    state: State
    rules_version: str | None
    items: list[RiskRead]
    label: str = RISK_LABEL


class PriorityResponse(BaseModel):
    incident_reference: str
    version: int | None
    state: State
    priority: dict[str, Any] | None
    label: str = HEURISTIC_LABEL


GraphNodeKind = Literal["observation", "asset", "symptom", "failure_mechanism", "consequence", "department",
                        "inspection_action", "repair_action", "hypothesis", "risk"]
GraphEdgeKind = Literal["observed", "knowledge", "hypothesis", "risk", "managed_by"]


class GraphNodeRead(BaseModel):
    id: str
    kind: GraphNodeKind
    label: str
    detail: dict[str, Any] = Field(default_factory=dict)


class GraphEdgeRead(BaseModel):
    id: str
    source: str
    target: str
    kind: GraphEdgeKind
    edge_type: str | None = None
    citation_id: str | None = None
    verification_status: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)


class GraphResponse(BaseModel):
    incident_reference: str
    version: int | None
    state: State
    graph_version: str | None
    nodes: list[GraphNodeRead]
    edges: list[GraphEdgeRead]


class CitationRead(BaseModel):
    citation_id: str
    chunk_id: str
    source_id: str | None
    title: str | None
    publisher: str | None
    url: str | None
    domain: str | None
    section_path: str | None
    page_start: int | None
    page_end: int | None
    excerpt: str = Field(max_length=300)
    licensing_note: str | None
    cited_by: list[str] = Field(default_factory=list)


class CitationsResponse(BaseModel):
    incident_reference: str
    version: int | None
    state: State
    retrieval_status: str | None
    items: list[CitationRead]
    note: str = "Excerpts are short quotations from the listed sources; consult the source for full context."


class HistoryItem(BaseModel):
    version: int
    status: str
    trigger: str
    is_stale: bool
    request_reason: str | None
    error_code: str | None
    model_name: str | None
    created_at: datetime
    completed_at: datetime | None


class IntelligenceHistory(BaseModel):
    incident_reference: str
    items: list[HistoryItem]


class GenerateResponse(BaseModel):
    incident_reference: str
    version: int
    job_status: Literal["queued"] = "queued"
