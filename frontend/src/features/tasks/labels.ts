import { domainLabel } from "@/features/incidents/shared";
import type { PublicStatus, TaskStatus, TaskType } from "@/types/tasks";

type Tone = "neutral" | "info" | "success" | "warning" | "critical" | "brand";

export const TASK_STATUS: Record<TaskStatus, { label: string; tone: Tone }> = {
  pending: { label: "Pending", tone: "neutral" },
  assigned: { label: "Assigned", tone: "info" },
  blocked: { label: "Blocked", tone: "warning" },
  acknowledged: { label: "Acknowledged", tone: "info" },
  in_progress: { label: "In progress", tone: "info" },
  awaiting_verification: { label: "Awaiting verification", tone: "warning" },
  completed: { label: "Completed", tone: "success" },
  rejected: { label: "Returned for rework", tone: "critical" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export const TASK_TYPE: Record<TaskType, string> = {
  inspection: "Inspection",
  safety: "Safety intervention",
  repair: "Conditional repair",
  verification: "Verification",
};

export const PUBLIC_STATUS: Record<PublicStatus, { label: string; tone: Tone; colour: string }> = {
  reported: { label: "Reported", tone: "warning", colour: "#D97706" },
  repair_planned: { label: "Repair planned", tone: "info", colour: "#2563EB" },
  repair_in_progress: { label: "Repair in progress", tone: "info", colour: "#7C3AED" },
  awaiting_verification: { label: "Awaiting verification", tone: "warning", colour: "#CA8A04" },
  resolved: { label: "Resolved", tone: "success", colour: "#16A34A" },
};

export const BAND_TONE: Record<string, Tone> = { critical: "critical", high: "warning", moderate: "info", low: "neutral" };

export const actionError = (status: number) =>
  status === 403 ? "Not permitted for your role or department." : status === 409 ? "The task changed or a rule blocks this step." : "";

/** Who confirms a finished step: the owning department's supervisor (never the submitter) or an administrator. */
export const verifierText = (department: string) =>
  `A ${domainLabel(department)} supervisor (not the person who submitted the work) or an administrator reviews the evidence and verifies completion.`;