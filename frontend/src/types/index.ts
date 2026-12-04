export type Role = "citizen" | "official" | "supervisor" | "admin";
export type Language = "en" | "ta";
export type Portal = "citizen" | "department" | "admin";

export interface User {
  id: string;
  email: string;
  display_name: string;
  role: Role;
  department_id: string | null;
  department_name: string | null;
  preferred_language: Language;
  is_active: boolean;
  activation_pending: boolean;
  created_at: string;
  sandbox?: boolean;
}

export interface AuthResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  sandbox?: boolean;
  user: User;
}

export interface Department {
  id: string;
  code: string;
  name: string;
  user_count: number | null;
}

export interface UserList {
  items: User[];
  total: number;
  page: number;
  page_size: number;
}

export type ComplaintStatus = "submitted" | "processing" | "awaiting_review";

export interface DomainCandidate {
  domain: "roads" | "water_supply" | "drainage" | "streetlights" | "electricity";
  confidence: number;
}

export interface ComplaintSummary {
  reference: string;
  status: ComplaintStatus;
  ai_status: string;
  description: string;
  preliminary_categories: DomainCandidate[];
  landmark: string | null;
  received_at: string;
}

export interface ComplaintDetail extends ComplaintSummary {
  submission_type: "citizen" | "guest";
  description_language: string;
  latitude: number | null;
  longitude: number | null;
  gps_accuracy_m: number | null;
  location_source: "device" | "manual" | "none";
  captured_at: string | null;
  safety_exception_reason: string | null;
  ai_consent: boolean;
  verification_flags: Record<string, unknown>;
  history: { from_status: string | null; to_status: string; actor_type: string; note: string | null; created_at: string }[];
  evidence: { id: string; kind: "photo" | "audio"; content_type: string; size_bytes: number; captured_at: string | null; possible_duplicate: boolean }[];
  ai: {
    transcript: { original_text: string; language: string; english_text: string | null } | null;
    vision: { description: string; visible_damage: string[]; hazards: string[]; consistency: string; consistency_reason: string } | null;
    classification: { candidates: DomainCandidate[]; uncertain: boolean; summary: string; safety_concern: boolean } | null;
    steps: Record<string, string>;
  };
  /** Reference of the incident this report is grouped under, if any. Never other reports. */
  incident_reference?: string | null;
}

export interface SubmitResult {
  reference: string;
  status: ComplaintStatus;
  received_at: string;
  ai_processing: "queued" | "not_requested";
  tracking_credential: string | null;
}

export interface ProvisionResult {
  user: User;
  activation_link: string;
  activation_expires_at: string;
}

export * from "./incidents";
