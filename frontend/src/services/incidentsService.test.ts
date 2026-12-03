import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "./apiClient";
import { incidentsService, validateReason } from "./incidentsService";

const ok = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("validateReason", () => {
  it("mirrors the server rule: 1–500 characters after trimming", () => {
    expect(validateReason("")).toBe("A reason is required.");
    expect(validateReason("   \n ")).toBe("A reason is required.");
    expect(validateReason("Same leak, 20 m apart")).toBeNull();
    expect(validateReason("x".repeat(500))).toBeNull();
    expect(validateReason(`  ${"x".repeat(500)}  `)).toBeNull();
    expect(validateReason("x".repeat(501))).toMatch(/at most 500/);
  });
});

describe("incidentsService", () => {
  afterEach(() => vi.restoreAllMocks());

  it("builds list queries without empty filters", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async () => ok({ items: [], total: 0, page: 2, page_size: 20 }));
    await incidentsService.list({ status: "all", domain: undefined, page: 2, page_size: 20 });
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/incidents\?status=all&page=2&page_size=20$/);
    await incidentsService.correlations({ cross_category: false, domain: "roads" });
    expect(String(fetchMock.mock.calls[1][0])).toMatch(/\/correlations\?cross_category=false&domain=roads$/);
  });

  it("encodes references and sends trimmed reasons as JSON POST bodies", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async () => ok({}));
    await incidentsService.approve("c-1", "  same pipe  ");
    await incidentsService.merge("INC-2026-A/B", " INC-2026-TARGET ", "duplicate");
    await incidentsService.split("INC-2026-A", ["CS-1"], "standalone", "unrelated");
    await incidentsService.reprocess("CS-9", "vision failed");

    const [approveUrl, approveInit] = fetchMock.mock.calls[0];
    expect(String(approveUrl)).toMatch(/\/correlations\/c-1\/approve$/);
    expect((approveInit as RequestInit).method).toBe("POST");
    expect(JSON.parse(String((approveInit as RequestInit).body))).toEqual({ reason: "same pipe" });

    expect(String(fetchMock.mock.calls[1][0])).toMatch(/\/incidents\/INC-2026-A%2FB\/merge$/);
    expect(JSON.parse(String((fetchMock.mock.calls[1][1] as RequestInit).body))).toEqual({ target_reference: "INC-2026-TARGET", reason: "duplicate" });
    expect(JSON.parse(String((fetchMock.mock.calls[2][1] as RequestInit).body)))
      .toEqual({ complaint_references: ["CS-1"], mode: "standalone", reason: "unrelated" });
    expect(String(fetchMock.mock.calls[3][0])).toMatch(/\/staff\/complaints\/CS-9\/reprocess$/);
  });

  it("surfaces 403 and 409 as ApiError", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ error: { code: "FORBIDDEN", message: "Not allowed." } }), { status: 403 }),
    );
    const error = await incidentsService.reject("c-1", "no").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(403);
  });
});
