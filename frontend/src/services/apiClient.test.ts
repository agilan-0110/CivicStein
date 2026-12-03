import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiRequest, refreshSession } from "./apiClient";
import { tokenStore } from "./tokenStore";

const user = { id: "1", email: "a@example.com", role: "citizen" };
const ok = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const fail = (status: number, code: string, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify({ error: { code, message: `${code} message`, detail: null } }), { status, headers });

describe("apiClient", () => {
  let setItem: ReturnType<typeof vi.spyOn>;
  beforeEach(() => {
    tokenStore.clear();
    setItem = vi.spyOn(Storage.prototype, "setItem");
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("refreshes once and retries once after a 401", async () => {
    tokenStore.set("expired-access");
    const fetchMock = vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(fail(401, "UNAUTHORIZED"))
      .mockResolvedValueOnce(ok({ access_token: "fresh-access", token_type: "bearer", expires_in: 900, user }))
      .mockResolvedValueOnce(ok(user));
    await expect(apiRequest("/users/me")).resolves.toEqual(user);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    const refreshCall = fetchMock.mock.calls[1];
    expect(String(refreshCall[0])).toContain("/auth/refresh");
    expect(new Headers((refreshCall[1] as RequestInit).headers).get("X-CivicStein-CSRF")).toBe("1");
    expect(new Headers((fetchMock.mock.calls[2][1] as RequestInit).headers).get("Authorization")).toBe("Bearer fresh-access");
  });

  it("shares one in-flight refresh between concurrent callers", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      ok({ access_token: "fresh", token_type: "bearer", expires_in: 900, user }),
    );
    await Promise.all([refreshSession(), refreshSession(), refreshSession()]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("parses the error envelope and Retry-After", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(fail(429, "TOO_MANY_REQUESTS", { "Retry-After": "120" }));
    const error = await apiRequest("/auth/login", { method: "POST" }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).code).toBe("TOO_MANY_REQUESTS");
    expect((error as ApiError).retryAfter).toBe(120);
  });

  it("clears the token when refresh fails and never writes tokens to storage", async () => {
    tokenStore.set("secret-access-token");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(fail(401, "SESSION_INVALID"));
    await expect(refreshSession()).rejects.toBeInstanceOf(ApiError);
    expect(tokenStore.get()).toBeNull();
    for (const call of setItem.mock.calls) expect(String(call[1])).not.toContain("secret-access-token");
  });
});