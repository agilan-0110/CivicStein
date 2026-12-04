export const STATUS_LABELS: Record<string, string> = {
  submitted: "Received",
  processing: "Advisory AI review in progress",
  awaiting_review: "Awaiting staff review",
  in_repair: "Repair work planned or in progress",
  resolved: "Resolved: repair verified",
};

export const AI_LABELS: Record<string, string> = {
  queued: "Queued",
  processing: "In progress",
  complete: "Complete",
  partial: "Partly complete",
  unavailable: "Unavailable, staff will review manually",
  skipped: "Not requested",
};

export const DOMAIN_LABELS: Record<string, string> = {
  roads: "Roads", water_supply: "Water Supply", drainage: "Drainage", streetlights: "Streetlights", electricity: "Electricity",
};

export const formatTime = (iso: string) => new Date(iso).toLocaleString();
