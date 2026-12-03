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
}

export interface AuthResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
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

export interface ProvisionResult {
  user: User;
  activation_link: string;
  activation_expires_at: string;
}