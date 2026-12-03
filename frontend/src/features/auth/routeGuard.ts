import type { Portal, Role, User } from "@/types";

export type AuthStatus = "loading" | "authenticated" | "anonymous";
export type RouteDecision = "loading" | "redirectToLogin" | "notAuthorized" | "allow";

/** Each portal signs in only its roles. The backend enforces the same mapping. */
export const PORTALS: Record<Portal, { loginPath: string; area: string; roles: readonly Role[] }> = {
  citizen: { loginPath: "/login", area: "/citizen", roles: ["citizen"] },
  department: { loginPath: "/official/login", area: "/official", roles: ["official", "supervisor"] },
  admin: { loginPath: "/admin/login", area: "/admin", roles: ["admin"] },
};

export function portalForRole(role: Role): Portal {
  if (role === "admin") return "admin";
  if (role === "official" || role === "supervisor") return "department";
  return "citizen";
}

/** Portal for a protected route, chosen from the roles the route requires. */
export function portalForRoles(roles: readonly Role[]): Portal {
  return portalForRole(roles[0] ?? "citizen");
}

export const homeFor = (role: Role): string => PORTALS[portalForRole(role)].area;
export const loginPathFor = (role: Role): string => PORTALS[portalForRole(role)].loginPath;

/** UI convenience only: the backend enforces every permission independently. */
export function decideRoute(status: AuthStatus, user: User | null, required: readonly Role[]): RouteDecision {
  if (status === "loading") return "loading";
  if (status === "anonymous" || !user) return "redirectToLogin";
  return required.includes(user.role) ? "allow" : "notAuthorized";
}

/**
 * Accept only same-origin relative paths. With a portal, the path must also
 * stay inside that portal's own area, so a login can never be redirected to
 * another role's workspace.
 */
export function safeReturnTo(value: string | null | undefined, portal?: Portal): string | null {
  if (!value || value.length > 300) return null;
  if (!value.startsWith("/") || value.startsWith("//")) return null;
  if ([...value].some((char) => char === "\\" || char.charCodeAt(0) < 32)) return null;
  if (portal) {
    const { area, loginPath } = PORTALS[portal];
    const path = value.split(/[?#]/)[0];
    if (path !== area && !path.startsWith(`${area}/`)) return null;
    if (path === loginPath) return null;
  }
  return value;
}