import { describe, expect, it } from "vitest";

import { readActivationToken } from "./ActivatePage";

describe("readActivationToken", () => {
  it("reads the fragment token and removes it from the address bar", () => {
    window.history.replaceState(null, "", "/activate#token=abc123");
    expect(readActivationToken()).toBe("abc123");
    expect(window.location.hash).toBe("");
    expect(window.location.pathname).toBe("/activate");
  });
});