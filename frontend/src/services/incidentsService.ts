import { apiRequest, json } from "@/services/apiClient";
import type {
  Candidate,
  CandidateStatus,
  DecisionResult,
  IncidentDetail,
  IncidentHistory,
  IncidentMember,
  IncidentStatusFilter,
  IncidentSummary,
  MergeResult,
  Paged,
  ReprocessResult,
  SplitResult,
  StaffOverview,
} from "@/types";
import { MAX_REASON_LENGTH } from "@/types";

export interface IncidentFilters {
  status?: IncidentStatusFilter;
  domain?: string;
  sort?: "updated" | "priority";
  page?: number;
  page_size?: number;
}

export interface CandidateFilters {
  /** Omit for the server default (`proposed`). */
  status?: CandidateStatus;
  cross_category?: boolean;
  domain?: string;
  page?: number;
  page_size?: number;
}

/** Mirrors the server ReasonBody rule: 1–500 characters after trimming. Returns an error message or null. */
export function validateReason(reason: string): string | null {
  const trimmed = reason.trim();
  if (!trimmed) return "A reason is required.";
  if (trimmed.length > MAX_REASON_LENGTH) return `Use at most ${MAX_REASON_LENGTH} characters.`;
  return null;
}

function query(params: Record<string, string | number | boolean | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

const ref = (reference: string) => encodeURIComponent(reference);
const post = (body: unknown): RequestInit => ({ method: "POST", ...json(body) });

export const incidentsService = {
  overview: () => apiRequest<StaffOverview>("/staff/overview"),

  list: (filters: IncidentFilters = {}) =>
    apiRequest<Paged<IncidentSummary>>(`/incidents${query({ ...filters })}`),
  get: (reference: string) => apiRequest<IncidentDetail>(`/incidents/${ref(reference)}`),
  complaints: (reference: string) => apiRequest<IncidentMember[]>(`/incidents/${ref(reference)}/complaints`),
  candidates: (reference: string, status?: CandidateStatus) =>
    apiRequest<Candidate[]>(`/incidents/${ref(reference)}/candidates${query({ status })}`),
  history: (reference: string) => apiRequest<IncidentHistory>(`/incidents/${ref(reference)}/history`),
  merge: (reference: string, targetReference: string, reason: string) =>
    apiRequest<MergeResult>(`/incidents/${ref(reference)}/merge`,
      post({ target_reference: targetReference.trim(), reason: reason.trim() })),
  split: (reference: string, complaintReferences: string[], mode: "new_incident" | "standalone", reason: string) =>
    apiRequest<SplitResult>(`/incidents/${ref(reference)}/split`,
      post({ complaint_references: complaintReferences, mode, reason: reason.trim() })),

  correlations: (filters: CandidateFilters = {}) =>
    apiRequest<Paged<Candidate>>(`/correlations${query({ ...filters })}`),
  correlation: (id: string) => apiRequest<Candidate>(`/correlations/${encodeURIComponent(id)}`),
  approve: (id: string, reason: string) =>
    apiRequest<DecisionResult>(`/correlations/${encodeURIComponent(id)}/approve`, post({ reason: reason.trim() })),
  reject: (id: string, reason: string) =>
    apiRequest<DecisionResult>(`/correlations/${encodeURIComponent(id)}/reject`, post({ reason: reason.trim() })),

  reprocess: (complaintReference: string, reason: string) =>
    apiRequest<ReprocessResult>(`/staff/complaints/${ref(complaintReference)}/reprocess`, post({ reason: reason.trim() })),
};
