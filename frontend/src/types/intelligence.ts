/** Staff intelligence API types (Spec 07). Mirrors backend `intelligence_schemas.py`. */

export type IntelligenceState = "none" | "pending" | "complete" | "insufficient_evidence" | "provider_failed" | "failed";
export type PriorityBand = "critical" | "high" | "moderate" | "low";
export type Severity = "low" | "moderate" | "high" | "critical";

export interface PrioritySummary {
  score: number | null;
  band: PriorityBand | null;
  override: boolean;
  safety_message: string | null;
  label: string;
}

export interface IntelligenceSummary {
  incident_reference: string;
  state: IntelligenceState;
  version: number | null;
  latest_version: number;
  is_stale: boolean;
  stale_reasons: string[];
  job_status: "queued" | "running" | null;
  trigger: string | null;
  generated_at: string | null;
  model_name: string | null;
  prompt_version: string | null;
  graph_version: string | null;
  knowledge_version: string | null;
  error_code: string | null;
  counts: { observations: number; citations: number; graph_edges: number; hypotheses: number; risks: number; candidate_risks: number };
  top_hypotheses: { title: string; evidence_strength: string }[];
  priority: PrioritySummary | null;
  limitations: string[];
  notes: string[];
}

export interface ResolvedRef {
  citation_id: string | null;
  underlying_id: string;
  label: string | null;
  detail: Record<string, unknown>;
}

export interface Hypothesis {
  index: number;
  title: string;
  mechanism: string;
  evidence_strength: "weak" | "moderate" | "strong";
  verification_status: string;
  badge: string;
  observation_refs: ResolvedRef[];
  edge_refs: ResolvedRef[];
  citation_refs: ResolvedRef[];
  contradicting_evidence: string[];
  missing_evidence: string[];
  recommended_inspections: string[];
}

export interface HypothesesResponse {
  incident_reference: string;
  version: number | null;
  state: IntelligenceState;
  items: Hypothesis[];
  notes: string[];
}

export interface Risk {
  candidate_ref: string;
  selected_by_model: boolean;
  consequence: string;
  affected_infrastructure: string[];
  edge_ids: string[];
  triggering_conditions: string[];
  citation_refs: ResolvedRef[];
  summary: string;
  severity: Severity;
  severity_cap: Severity;
  uncertainty: string;
  uncertainty_note: string;
  recommended_action: string;
  label: string;
}

export interface RisksResponse {
  incident_reference: string;
  version: number | null;
  state: IntelligenceState;
  rules_version: string | null;
  items: Risk[];
  label: string;
}

export interface PriorityComponent {
  score: number | null;
  weight: number;
  kind: "core" | "optional";
  missing: boolean;
  evidence: string[];
}

export interface PriorityDetail {
  score: number;
  band: PriorityBand;
  computed_band: PriorityBand;
  components: Record<string, PriorityComponent>;
  missing_signals: string[];
  override: { codes: string[]; matched_terms: string[]; complaint_references: string[]; message: string } | null;
  rules_version: string;
  label: string;
}

export interface PriorityResponse {
  incident_reference: string;
  version: number | null;
  state: IntelligenceState;
  priority: PriorityDetail | null;
  label: string;
}

export type GraphNodeKind =
  | "observation" | "asset" | "symptom" | "failure_mechanism" | "consequence" | "department"
  | "inspection_action" | "repair_action" | "hypothesis" | "risk";
export type GraphEdgeKind = "observed" | "knowledge" | "hypothesis" | "risk" | "managed_by";

export interface IntelGraphNode {
  id: string;
  kind: GraphNodeKind;
  label: string;
  detail: Record<string, unknown>;
}

export interface IntelGraphEdge {
  id: string;
  source: string;
  target: string;
  kind: GraphEdgeKind;
  edge_type: string | null;
  citation_id: string | null;
  verification_status: string | null;
  detail: Record<string, unknown>;
}

export interface GraphResponse {
  incident_reference: string;
  version: number | null;
  state: IntelligenceState;
  graph_version: string | null;
  nodes: IntelGraphNode[];
  edges: IntelGraphEdge[];
}

export interface Citation {
  citation_id: string;
  chunk_id: string;
  source_id: string | null;
  title: string | null;
  publisher: string | null;
  url: string | null;
  domain: string | null;
  section_path: string | null;
  page_start: number | null;
  page_end: number | null;
  excerpt: string;
  licensing_note: string | null;
  cited_by: string[];
}

export interface CitationsResponse {
  incident_reference: string;
  version: number | null;
  state: IntelligenceState;
  retrieval_status: string | null;
  items: Citation[];
  note: string;
}

export interface IntelligenceHistoryItem {
  version: number;
  status: string;
  trigger: string;
  is_stale: boolean;
  request_reason: string | null;
  error_code: string | null;
  model_name: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface GenerateResponse {
  incident_reference: string;
  version: number;
  job_status: "queued";
}
