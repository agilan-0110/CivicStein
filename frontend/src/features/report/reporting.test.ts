import { afterEach, describe, expect, it, vi } from "vitest";

import { apiRequest } from "@/services/apiClient";
import { complaintsService } from "@/services/complaintsService";
import { tokenStore } from "@/services/tokenStore";

import { buildReportForm, needsSafetyReason, type ReportDraft } from "./ReportDraft";

const base: ReportDraft = {
  description: " Pipe leaking ", language: "ta", audio: null, photo: null, photoCapturedAt: null,
  device: { latitude: 13.08, longitude: 80.27, accuracy: 12, capturedAt: "2026-12-03T05:00:00.000Z" },
  manual: null, landmark: "Bus stop", safetyReason: "", aiConsent: true,
};

afterEach(() => {
  vi.restoreAllMocks();
  tokenStore.clear();
});

describe("multipart requests", () => {
  it("never sends a JSON content type with FormData", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    await apiRequest("/complaints", { method: "POST", body: new FormData() });
    expect(new Headers((fetchMock.mock.calls[0][1] as RequestInit).headers).get("Content-Type")).toBeNull();
  });

  it("keeps an explicit guest Authorization header instead of the bearer token", async () => {
    tokenStore.set("citizen-access-token");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    await complaintsService.get("CS-2026-ABCDEFGH", "guest-secret-credential");
    const [url, init] = fetchMock.mock.calls[0];
    expect(new Headers((init as RequestInit).headers).get("Authorization")).toBe("Guest guest-secret-credential");
    expect(String(url)).not.toContain("guest-secret-credential");
  });
});

describe("buildReportForm", () => {
  it("sends device location, landmark, consent and trimmed text", () => {
    const form = buildReportForm(base);
    expect(form.get("description")).toBe("Pipe leaking");
    expect([form.get("latitude"), form.get("longitude"), form.get("accuracy"), form.get("location_source")]).toEqual(["13.08", "80.27", "12", "device"]);
    expect(form.get("landmark")).toBe("Bus stop");
    expect(form.get("ai_consent")).toBe("true");
    expect(form.has("department")).toBe(false);
  });

  it("uses the citizen-selected location and keeps the device position", () => {
    const form = buildReportForm({ ...base, manual: { latitude: 13.05, longitude: 80.25 } });
    expect([form.get("latitude"), form.get("location_source"), form.get("device_latitude")]).toEqual(["13.05", "manual", "13.08"]);
  });

  it("requires a safety reason without photo or location", () => {
    expect(needsSafetyReason(base)).toBe(true);
    expect(needsSafetyReason({ ...base, photo: new Blob(["x"], { type: "image/jpeg" }) })).toBe(false);
    expect(buildReportForm({ ...base, device: null }).get("location_source")).toBe("none");
  });
});
