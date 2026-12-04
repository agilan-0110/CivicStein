import { apiRequest, json } from "@/services/apiClient";
import type {
  CitationsResponse,
  GenerateResponse,
  GraphResponse,
  HypothesesResponse,
  IntelligenceHistoryItem,
  IntelligenceSummary,
  PriorityResponse,
  RisksResponse,
} from "@/types/intelligence";

const path = (reference: string, suffix = "", version?: number | null) =>
  `/incidents/${encodeURIComponent(reference)}/intelligence${suffix}${version ? `?version=${version}` : ""}`;

export const intelligenceService = {
  summary: (reference: string, version?: number | null) => apiRequest<IntelligenceSummary>(path(reference, "", version)),
  hypotheses: (reference: string, version?: number | null) =>
    apiRequest<HypothesesResponse>(path(reference, "/hypotheses", version)),
  risks: (reference: string, version?: number | null) => apiRequest<RisksResponse>(path(reference, "/risks", version)),
  priority: (reference: string, version?: number | null) =>
    apiRequest<PriorityResponse>(path(reference, "/priority", version)),
  graph: (reference: string, version?: number | null) => apiRequest<GraphResponse>(path(reference, "/graph", version)),
  citations: (reference: string, version?: number | null) =>
    apiRequest<CitationsResponse>(path(reference, "/citations", version)),
  history: (reference: string) =>
    apiRequest<{ incident_reference: string; items: IntelligenceHistoryItem[] }>(path(reference, "/history")),
  generate: (reference: string, reason: string) =>
    apiRequest<GenerateResponse>(path(reference, "/generate"), { method: "POST", ...json({ reason: reason.trim() }) }),
};
