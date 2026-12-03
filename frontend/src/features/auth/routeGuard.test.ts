import { describe, expect, it } from "vitest";

import type { Role, User } from "@/types";

import { decideRoute, homeFor, loginPathFor, PORTALS, portalForRoles, safeReturnTo } from "./routeGuard";

const user = (role: Role): User => ({
  id: "1", email: "a@example.com", display_name: "A", role, department_id: null, department_name: null,
  preferred_language: "en", is_active: true, activation_pending: false, created_at: "2026-01-01T00:00:00Z",
});

describe("decideRoute", () => {
  it("waits while the session is restored", () => {
    expect(decideRoute("loading", null, ["citizen"])).toBe("loading");
  });
  it("sends anonymous visitors to login", () => {
    expect(decideRoute("anonymous", null, ["admin"])).toBe("redirectToLogin");
  });
  it.each([
    ["citizen", ["citizen"], "allow"],
    ["citizen", ["admin"], "notAuthorized"],
    ["official", ["official", "supervisor"], "allow"],
    ["supervisor", ["admin"], "notAuthorized"],
    ["admin", ["admin"], "allow"],
    ["admin", ["citizen"], "notAuthorized"],
  ] as const)("%s on %j -> %s", (role, roles, expected) => {
    expect(decideRoute("authenticated", user(role), roles)).toBe(expected);
  });
});

describe("portals", () => {
  it("maps each role to its workspace and login portal", () => {
    expect([homeFor("citizen"), loginPathFor("citizen")]).toEqual(["/citizen", "/login"]);
    expect([homeFor("official"), loginPathFor("official")]).toEqual(["/official", "/official/login"]);
    expect([homeFor("supervisor"), loginPathFor("supervisor")]).toEqual(["/official", "/official/login"]);
    expect([homeFor("admin"), loginPathFor("admin")]).toEqual(["/admin", "/admin/login"]);
  });
  it("picks the protected route's portal from its required roles", () => {
    expect(PORTALS[portalForRoles(["admin"])].loginPath).toBe("/admin/login");
    expect(PORTALS[portalForRoles(["official", "supervisor"])].loginPath).toBe("/official/login");
    expect(PORTALS[portalForRoles(["citizen"])].loginPath).toBe("/login");
  });
});

describe("safeReturnTo", () => {
  it.each(["//evil.example", "https://evil.example", "/\\evil", "\\\\evil", "javascript:alert(1)", "", "relative"])(
    "rejects %s", (value) => expect(safeReturnTo(value)).toBeNull(),
  );
  it("accepts same-origin paths", () => {
    expect(safeReturnTo("/admin/users?page=2")).toBe("/admin/users?page=2");
  });
  it("keeps each portal inside its own area", () => {
    expect(safeReturnTo("/admin/users?page=2", "admin")).toBe("/admin/users?page=2");
    expect(safeReturnTo("/official", "department")).toBe("/official");
    expect(safeReturnTo("/citizen/profile", "citizen")).toBe("/citizen/profile");
    expect(safeReturnTo("/admin/users", "citizen")).toBeNull();
    expect(safeReturnTo("/citizen", "admin")).toBeNull();
    expect(safeReturnTo("/administrator", "admin")).toBeNull();
    expect(safeReturnTo("/admin/login", "admin")).toBeNull();
    expect(safeReturnTo("/official/login", "department")).toBeNull();
  });
});