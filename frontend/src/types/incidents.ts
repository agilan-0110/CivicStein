/** Staff incident and correlation types. Mirrors backend/app/modules/incidents/schemas.py. */

export type IncidentStatus = "open" | "merged" | "closed";
export type IncidentStatusFilter = IncidentStatus | "all";
export type CandidateStatus = "proposed" | "auto_approved" | "approved" | "rejected" | "not_eligible";
export type ComponentName = "spatial" | "dependency" | "semantic" | "temporal" | "history";

/** Server limit for decision, merge, split and reprocess reasons. */
export const MAX_REASON_LENGTH = 500;

export interface Paged<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

/** Sanitized complaint fields: no reporter identity, credentials or evidence links. */
export interface ComplaintBrief {
  reference: string;
  status: string;
  ai_status: string;
  domain: string | null;
  description_excerpt: string;
  received_at: string;
  latitude: number | null;
  longitude: number | null;
  gps_accuracy_m: number | null;
  distance_from_centroid_m?: number | null;
}

export interface IncidentMember extends ComplaintBrief {
  membership_source: string;
  joined_at: string;
}

export interface IncidentSummary {
  reference: string;
  status: IncidentStatus;
  title: string;
  domains: string[];
  primary_domain: string | null;
  centroid_latitude: number | null;
  centroid_longitude: number | null;
  active_complaints: number;
  merged_into_reference: string | null;
  created_by_type: string;
  created_at: string;
  updated_at: string;
  /** Spec 07 heuristic priority (optional for older responses). */
  priority_score?: number | null;
  priority_band?: "critical" | "high" | "moderate" | "low" | null;
  priority_override?: boolean;
}

export interface IncidentDetail extends IncidentSummary {
  complaints: IncidentMember[];
  pending_candidates: number;
  note: string;
}

export interface ComponentScore {
  score: number | null;
  weight: number | null;
  missing: boolean;
  explanation: string | null;
  evidence: Record<string, unknown>;
}

export interface Candidate {
  id: string;
  status: CandidateStatus;
  complaint: ComplaintBrief;
  related_complaint: ComplaintBrief;
  complaint_incident_reference: string | null;
  related_incident_reference: string | null;
  total_score: number;
  /** Keyed by ComponentName; any component may be absent from older rows. */
  components: Record<string, ComponentScore>;
  missing: string[];
  best_domains: string[] | null;
  eligible: boolean;
  auto_eligible: boolean;
  cross_category: boolean;
  requires_supervisor: boolean;
  distance_m: number | null;
  engine_version: string;
  rules_version: string;
  decided_at: string | null;
  decision_reason: string | null;
  created_at: string;
  note: string;
}

export interface DecisionResult {
  candidate: Candidate;
  incident_reference: string | null;
  created_incident: boolean;
  note: string;
}

export interface MergeResult {
  source_reference: string;
  target_reference: string;
  moved_complaints: string[];
  note: string;
}

export interface SplitResult {
  incident_reference: string;
  new_incident_reference: string | null;
  removed_complaints: string[];
  note: string;
}

export interface HistoryEntry {
  kind: "event" | "audit";
  type: string;
  actor_type: string;
  actor_user_id: string | null;
  reason: string | null;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface IncidentHistory {
  reference: string;
  items: HistoryEntry[];
}

export interface StaffOverview {
  active_incidents: number;
  complaints_in_active_incidents: number;
  pending_proposals: number;
  pending_cross_category: number;
  auto_grouped: number;
  approved: number;
  rejected: number;
  scope: string;
  /** Spec 07: open in-scope incidents by heuristic priority band and intelligence state. */
  priority_bands?: Record<"critical" | "high" | "moderate" | "low" | "unscored", number>;
  intelligence?: Record<"none" | "pending" | "complete" | "stale" | "insufficient_evidence" | "failed", number>;
}

export interface ReprocessResult {
  reference: string;
  previous_version: number;
  analysis_version: number;
  status: string;
  job_status: "queued";
}
