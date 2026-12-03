import { apiRequest, CSRF_HEADERS, json, refreshSession } from "@/services/apiClient";
import { tokenStore } from "@/services/tokenStore";
import type { AuthResponse, Language, User } from "@/types";

export const authService = {
  async login(email: string, password: string): Promise<User> {
    const body = await apiRequest<AuthResponse>("/auth/login", { method: "POST", ...json({ email, password }) });
    tokenStore.set(body.access_token);
    return body.user;
  },
  register(payload: {
    email: string;
    password: string;
    display_name: string;
    preferred_language: Language;
    accept_terms: true;
  }): Promise<User> {
    return apiRequest<User>("/auth/register", { method: "POST", ...json(payload) });
  },
  async restore(): Promise<User> {
    return (await refreshSession()).user;
  },
  async logout(): Promise<void> {
    try {
      await apiRequest<void>("/auth/logout", { method: "POST", headers: CSRF_HEADERS });
    } finally {
      tokenStore.clear();
    }
  },
  activate(token: string, password: string): Promise<void> {
    return apiRequest<void>("/auth/activate", { method: "POST", ...json({ token, password }) });
  },
  changePassword(current_password: string, new_password: string): Promise<void> {
    return apiRequest<void>("/auth/change-password", { method: "POST", ...json({ current_password, new_password }) });
  },
  me(): Promise<User> {
    return apiRequest<User>("/auth/me");
  },
  updateProfile(payload: { display_name?: string; preferred_language?: Language }): Promise<User> {
    return apiRequest<User>("/users/me", { method: "PATCH", ...json(payload) });
  },
};