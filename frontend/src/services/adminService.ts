import { apiRequest, json } from "@/services/apiClient";
import type { Department, ProvisionResult, Role, User, UserList } from "@/types";

export interface UserFilters {
  role?: Role | "";
  is_active?: "" | "true" | "false";
  q?: string;
  page?: number;
  page_size?: number;
}

export const adminService = {
  departments: () => apiRequest<Department[]>("/admin/departments"),
  listUsers(filters: UserFilters = {}): Promise<UserList> {
    const params = new URLSearchParams();
    Object.entries(filters).forEach(([key, value]) => {
      if (value !== undefined && value !== "") params.set(key, String(value));
    });
    const query = params.toString();
    return apiRequest<UserList>(`/admin/users${query ? `?${query}` : ""}`);
  },
  createUser: (payload: { email: string; display_name: string; role: Exclude<Role, "citizen">; department_id: string | null }) =>
    apiRequest<ProvisionResult>("/admin/users", { method: "POST", ...json(payload) }),
  deactivate: (id: string) => apiRequest<User>(`/admin/users/${id}/deactivate`, { method: "POST" }),
  reactivate: (id: string) => apiRequest<User>(`/admin/users/${id}/reactivate`, { method: "POST" }),
  reissue: (id: string) => apiRequest<ProvisionResult>(`/admin/users/${id}/reissue-activation`, { method: "POST" }),
};