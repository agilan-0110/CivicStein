import { apiRequest, json, uploadForm } from "@/services/apiClient";
import type {
  Assignee, ClosureCheck, PlanList, PlanStep, PublicIncidentDetail, PublicIncidentList, PublicStatus, RepairGraph,
  RepairPlan, TaskDetail, TaskList, TaskStatus,
} from "@/types/tasks";

const enc = encodeURIComponent;
const incident = (reference: string, suffix: string) => `/incidents/${enc(reference)}${suffix}`;
const task = (reference: string, suffix = "") => `/tasks/${enc(reference)}${suffix}`;
const post = <T>(path: string, body: unknown = {}) => apiRequest<T>(path, { method: "POST", ...json(body) });

export interface TaskFilters {
  status?: TaskStatus | "open" | "";
  incident?: string;
  mine?: boolean;
  page?: number;
}

export function taskQuery(filters: TaskFilters): string {
  const params = new URLSearchParams();
  if (filters.status !== undefined) params.set("status", filters.status || "open");
  if (filters.incident) params.set("incident", filters.incident.trim().toUpperCase());
  if (filters.mine) params.set("mine", "true");
  if (filters.page && filters.page > 1) params.set("page", String(filters.page));
  const query = params.toString();
  return query ? `?${query}` : "";
}

export interface EvidenceInput {
  phase: "before" | "during" | "after";
  photo?: Blob | null;
  sourceEvidenceId?: string | null;
  capturedAt?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  accuracy?: number | null;
  notes?: string;
}

export function evidenceForm(input: EvidenceInput): FormData {
  const form = new FormData();
  form.set("phase", input.phase);
  if (input.photo) form.set("photo", input.photo, "repair.jpg");
  if (input.sourceEvidenceId) form.set("source_evidence_id", input.sourceEvidenceId);
  if (input.capturedAt) form.set("captured_at", input.capturedAt);
  if (input.latitude != null && input.longitude != null) {
    form.set("latitude", String(input.latitude));
    form.set("longitude", String(input.longitude));
  }
  if (input.accuracy != null) form.set("accuracy", String(input.accuracy));
  if (input.notes?.trim()) form.set("notes", input.notes.trim());
  return form;
}

export const tasksService = {
  list: (filters: TaskFilters = {}) => apiRequest<TaskList>(`/tasks${taskQuery({ status: "open", ...filters })}`),
  detail: (reference: string) => apiRequest<TaskDetail>(task(reference)),
  assignees: (department?: string) =>
    apiRequest<Assignee[]>(`/tasks/assignees${department ? `?department=${enc(department)}` : ""}`),
  assign: (reference: string, assigneeId: string) => post<TaskDetail>(task(reference, "/assign"), { assignee_id: assigneeId }),
  acknowledge: (reference: string) => post<TaskDetail>(task(reference, "/acknowledge")),
  start: (reference: string) => post<TaskDetail>(task(reference, "/start")),
  submit: (reference: string, note?: string) => post<TaskDetail>(task(reference, "/submit"), { note: note?.trim() || null }),
  verify: (reference: string, reason: string) => post<TaskDetail>(task(reference, "/verify"), { reason: reason.trim() }),
  reject: (reference: string, reason: string) => post<TaskDetail>(task(reference, "/reject"), { reason: reason.trim() }),
  cancel: (reference: string, kind: "not_required" | "invalid", reason: string) =>
    post<TaskDetail>(task(reference, "/cancel"), { kind, reason: reason.trim() }),
  evidenceException: (reference: string, reason: string) =>
    post<TaskDetail>(task(reference, "/evidence-exception"), { reason: reason.trim() }),
  addEvidence: (reference: string, input: EvidenceInput, onProgress?: (f: number) => void) =>
    uploadForm<TaskDetail>(task(reference, "/evidence"), evidenceForm(input), { withToken: true, onProgress }),
  evidenceUrl: (reference: string, evidenceId: string) =>
    apiRequest<{ url: string; expires_in: number }>(task(reference, `/evidence/${enc(evidenceId)}/url`)),

  plans: (reference: string) => apiRequest<PlanList>(incident(reference, "/repair-plans")),
  propose: (reference: string, correction?: { departments: string[]; reason: string }) =>
    post<RepairPlan>(incident(reference, "/repair-plans"),
      correction ? { departments: correction.departments, reason: correction.reason.trim() } : {}),
  revise: (reference: string, version: number, steps: PlanStep[], reason: string) =>
    apiRequest<RepairPlan>(incident(reference, `/repair-plans/${version}`), { method: "PUT", ...json({ steps, reason: reason.trim() }) }),
  approve: (reference: string, version: number, reason: string) =>
    post<RepairPlan>(incident(reference, `/repair-plans/${version}/approve`), { reason: reason.trim() }),
  graph: (reference: string) => apiRequest<RepairGraph>(incident(reference, "/repair-graph")),
  closureCheck: (reference: string) => apiRequest<ClosureCheck>(incident(reference, "/closure-check")),
  close: (reference: string, reason: string) =>
    post<{ incident_reference: string; status: string; closed_at: string; cancelled_mandatory: string[]; complaints_updated: number }>(
      incident(reference, "/close"), { reason: reason.trim() }),
  publicNotice: (reference: string, notice: string | null, reason: string) =>
    apiRequest<{ public_notice: string | null }>(incident(reference, "/public-notice"),
      { method: "PUT", ...json({ notice: notice?.trim() || null, reason: reason.trim() }) }),
};

export const publicService = {
  incidents: (filters: { domain?: string; status?: PublicStatus | "" } = {}) => {
    const params = new URLSearchParams();
    if (filters.domain) params.set("domain", filters.domain);
    if (filters.status) params.set("status", filters.status);
    const query = params.toString();
    return apiRequest<PublicIncidentList>(`/public/incidents${query ? `?${query}` : ""}`);
  },
  incident: (reference: string) => apiRequest<PublicIncidentDetail>(`/public/incidents/${enc(reference)}`),
};
