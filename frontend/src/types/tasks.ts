// Mirrors backend/app/modules/tasks/schemas.py and app/modules/public/service.py (Specs 08 to 10).

export type TaskStatus =
  | "pending" | "assigned" | "blocked" | "acknowledged" | "in_progress"
  | "awaiting_verification" | "completed" | "rejected" | "cancelled";
export type TaskType = "inspection" | "safety" | "repair" | "verification";
export type Band = "critical" | "high" | "moderate" | "low";
export type TaskAction = "acknowledge" | "start" | "submit" | "verify" | "reject" | "cancel" | "assign"
  | "add_evidence" | "evidence_exception";

export interface SourceRef {
  kind: "graph_edge" | "intelligence";
  ref: string;
  source_id: string | null;
  page_start: number | null;
  page_end: number | null;
  label: string | null;
}

export interface PlanStep {
  key: string;
  department: string;
  task_type: TaskType;
  title: string;
  description: string;
  mandatory: boolean;
  safety: boolean;
  conditional: boolean;
  priority_band: Band;
  requires_before: boolean;
  requires_after: boolean;
  depends_on: { key: string; kind: "mandatory" | "advisory" }[];
  source_refs: SourceRef[];
}

export interface PlanBasis {
  note?: string;
  observed?: { complaint_reference: string; domain: string | null }[];
  intelligence?: {
    available: boolean;
    version?: number;
    status?: string;
    override?: boolean;
    critical_risk?: boolean;
    hypotheses?: { title: string; verification_status: string; evidence_strength?: string }[];
    risks?: { consequence: string; severity: string }[];
  };
  safety_step_reason?: string | null;
}

export interface RepairPlan {
  incident_reference: string;
  version: number;
  status: "proposed" | "superseded" | "approved";
  rules_version: string;
  intelligence_version: number | null;
  cross_department: boolean;
  departments: string[];
  steps: PlanStep[];
  stages: Record<string, number>;
  basis: PlanBasis;
  change_reason: string | null;
  approved_at: string | null;
  approval_reason: string | null;
  created_at: string;
  note: string;
}

export interface PlanList {
  incident_reference: string;
  items: RepairPlan[];
  can_propose: boolean;
  can_approve: boolean;
}

export interface Sla {
  response_due_at: string;
  resolution_due_at: string;
  response_overdue: boolean;
  resolution_overdue: boolean;
  note: string;
}

export interface TaskSummary {
  reference: string;
  incident_reference: string;
  department: string;
  department_name: string;
  title: string;
  task_type: TaskType;
  priority_band: Band;
  mandatory: boolean;
  safety: boolean;
  conditional: boolean;
  status: TaskStatus;
  assigned_to_me: boolean;
  assignee_name: string | null;
  created_at: string;
  updated_at: string;
  sla: Sla | null;
}

export interface TaskList {
  items: TaskSummary[];
  total: number;
  page: number;
  page_size: number;
  scope: string;
}

export interface TaskLink {
  reference: string;
  title: string;
  department: string;
  status: TaskStatus;
  kind: "mandatory" | "advisory";
  satisfied: boolean;
}

export interface TaskEvidence {
  id: string;
  phase: "before" | "during" | "after";
  content_type: string | null;
  size_bytes: number | null;
  latitude: number | null;
  longitude: number | null;
  gps_accuracy_m: number | null;
  captured_at: string | null;
  notes: string | null;
  from_complaint: boolean;
  possible_duplicate: boolean;
  created_at: string;
}

export interface TaskEventItem {
  event_type: string;
  from_status: string | null;
  to_status: string | null;
  actor_name: string | null;
  reason: string | null;
  created_at: string;
}

export interface TaskDetail extends TaskSummary {
  description: string;
  requires_before: boolean;
  requires_after: boolean;
  evidence_exception_reason: string | null;
  cancellation_kind: "not_required" | "invalid" | null;
  status_reason: string | null;
  work_notes: string | null;
  source_refs: SourceRef[];
  prerequisites: TaskLink[];
  dependents: TaskLink[];
  blocked_by: string[];
  evidence: TaskEvidence[];
  events: TaskEventItem[];
  permissions: { can_act: boolean; can_manage: boolean; allowed_actions: TaskAction[] };
  assigned_at: string | null;
  acknowledged_at: string | null;
  started_at: string | null;
  submitted_at: string | null;
  completed_at: string | null;
  evidence_note: string;
}

export interface Assignee {
  id: string;
  name: string;
  role: string;
}

export interface GraphTask {
  reference: string;
  step_key: string;
  title: string;
  department: string;
  task_type: TaskType;
  status: TaskStatus;
  mandatory: boolean;
  safety: boolean;
  conditional: boolean;
  stage: number;
  blocked_by: string[];
}

export interface RepairGraph {
  incident_reference: string;
  plan_version: number | null;
  tasks: GraphTask[];
  dependencies: { source: string; target: string; kind: "mandatory" | "advisory"; satisfied: boolean }[];
}

export interface Gate {
  code: string;
  passed: boolean;
  message: string;
  tasks: string[];
}

export interface ClosureCheck {
  incident_reference: string;
  status: string;
  can_close: boolean;
  gates: Gate[];
  cancelled_mandatory: string[];
  can_approve_closure: boolean;
}

export type PublicStatus = "reported" | "repair_planned" | "repair_in_progress" | "awaiting_verification" | "resolved";

export interface PublicIncident {
  reference: string;
  primary_domain: string | null;
  domains: string[];
  public_status: PublicStatus;
  latitude: number;
  longitude: number;
  report_count: number;
  progress: { department: string; not_started: number; in_progress: number; done: number }[];
  opened_at: string;
  closed_at: string | null;
  public_notice: string | null;
  safety_advice: string | null;
}

export interface PublicIncidentList {
  items: PublicIncident[];
  total: number;
  page: number;
  page_size: number;
  disclaimer: string;
}

export interface PublicIncidentDetail extends PublicIncident {
  milestones: { code: string; label: string; at: string }[];
  disclaimer: string;
}
