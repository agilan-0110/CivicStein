import { describe, expect, it } from "vitest";

import { ApiError } from "@/services/apiClient";

import { errorMessage } from "./messages";

describe("errorMessage", () => {
  it("explains cold starts for gateway and network errors", () => {
    for (const status of [0, 502, 504]) {
      expect(errorMessage(new ApiError(status, "HTTP_ERROR", "x"))).toMatch(/starting up after a pause/);
    }
  });
  it("explains temporary unavailability but keeps storage messages", () => {
    expect(errorMessage(new ApiError(503, "SERVICE_UNAVAILABLE", "Database is unreachable."))).toMatch(/temporarily unavailable/);
    expect(errorMessage(new ApiError(503, "STORAGE_UNAVAILABLE", "Your report could not be saved right now.")))
      .toBe("Your report could not be saved right now.");
  });
  it("keeps server messages and rate-limit waits", () => {
    expect(errorMessage(new ApiError(409, "CONFLICT", "Already decided."))).toBe("Already decided.");
    expect(errorMessage(new ApiError(429, "TOO_MANY_REQUESTS", "x", null, 120))).toMatch(/about 2 minutes/);
  });
});
