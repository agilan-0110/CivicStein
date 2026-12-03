import type { Role, User } from "@/types";

export type AuthStatus = "loading" | "authenticated" | "anonymous";
export type RouteDecision = "loading" | "redirectToLogin" | "notAuthorized" | "allow";

/** UI convenience only: the backend enforces every permission independently. */
export function decideRoute(status: AuthStatus, user: User | null, required: readonly Role[]): RouteDecision {
  if (status === "loading") return "loading";
  if (status === "anonymous" || !user) return "redirectToLogin";
  return required.includes(user.role) ? "allow" : "notAuthorized";
}

export function homeFor(role: Role): string {
  if (role === "admin") return "/admin";
  if (role === "official" || role === "supervisor") return "/official";
  return "/citizen";
}

/** Accept only same-origin relative paths to prevent open redirects. */
export function safeReturnTo(value: string | null | undefined): string | null {
  if (!value || value.length > 300) return null;
  if (!value.startsWith("/") || value.startsWith("//") || value.startsWith("/\\")) return null;
  if ([...value].some((char) => char === "\\" || char.charCodeAt(0) < 32)) return null;
  return value;
}

export const STAFF_ROLES: readonly Role[] = ["official", "supervisor"];