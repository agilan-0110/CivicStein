import { describe, expect, it } from "vitest";

import type { Role, User } from "@/types";

import { decideRoute, homeFor, safeReturnTo } from "./routeGuard";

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

describe("homeFor", () => {
  it("maps each role to its workspace", () => {
    expect(homeFor("citizen")).toBe("/citizen");
    expect(homeFor("official")).toBe("/official");
    expect(homeFor("supervisor")).toBe("/official");
    expect(homeFor("admin")).toBe("/admin");
  });
});

describe("safeReturnTo", () => {
  it.each(["//evil.example", "https://evil.example", "/\\evil", "\\\\evil", "javascript:alert(1)", "", "relative"])(
    "rejects %s", (value) => expect(safeReturnTo(value)).toBeNull(),
  );
  it("accepts same-origin paths", () => {
    expect(safeReturnTo("/admin/users?page=2")).toBe("/admin/users?page=2");
  });
});