import { ApiError } from "@/services/apiClient";

const RULES: Record<string, string> = {
  too_short: "Use at least 12 characters.",
  too_long: "Use at most 128 characters.",
  matches_identity: "Do not use your email or name as the password.",
  common_password: "This password is too common. Choose something less predictable.",
  same_as_current: "The new password must differ from the current one.",
};

export function passwordRuleMessages(error: unknown): string[] {
  if (error instanceof ApiError && error.code === "PASSWORD_POLICY_VIOLATION" && Array.isArray(error.detail)) {
    return error.detail.map((rule) => RULES[String(rule)] ?? "The password does not meet the policy.");
  }
  return [];
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) {
      const wait = error.retryAfter ? Math.ceil(error.retryAfter / 60) : null;
      return wait ? `Too many attempts. Try again in about ${wait} minute${wait === 1 ? "" : "s"}.` : "Too many attempts. Try again later.";
    }
    // Free hosting sleeps when idle; the first request after a pause can fail while the server starts.
    if (error.status === 0 || error.status === 502 || error.status === 504 || error.code === "HTTP_ERROR") {
      return "The service could not be reached. It may be starting up after a pause (free hosting can take about a minute). Try again shortly.";
    }
    if (error.status === 503 && error.code !== "STORAGE_UNAVAILABLE") {
      return "The service is temporarily unavailable, possibly while it starts up or reconnects to the database. Try again shortly.";
    }
    return error.message;
  }
  return "Something went wrong. Check your connection and try again.";
}

export const ROLE_LABELS = { citizen: "Citizen", official: "Department official", supervisor: "Supervisor", admin: "Administrator" } as const;