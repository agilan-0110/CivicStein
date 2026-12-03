import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { BrowserRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { authService } from "@/services/authService";

import { ActivatePage, parseActivationToken } from "./ActivatePage";

const TOKEN = "Abc123_-tokenValueFromServer000000000000000";

function LoginStub({ label }: { label: string }) {
  const location = useLocation();
  return <p>{label}: {(location.state as { notice?: string } | null)?.notice}</p>;
}

function renderActivation() {
  return render(
    <StrictMode>
      <BrowserRouter>
        <Routes>
          <Route path="/activate" element={<ActivatePage />} />
          <Route path="/admin/login" element={<LoginStub label="admin portal" />} />
          <Route path="/official/login" element={<LoginStub label="department portal" />} />
        </Routes>
      </BrowserRouter>
    </StrictMode>,
  );
}

describe("parseActivationToken", () => {
  it("is pure and reads only the fragment", () => {
    expect(parseActivationToken(`#token=${TOKEN}`)).toBe(TOKEN);
    expect(parseActivationToken("")).toBeNull();
    expect(parseActivationToken("#other=1")).toBeNull();
    expect(parseActivationToken("#token=%E0%A4%A")).toBeNull();
  });
});

describe("ActivatePage under StrictMode", () => {
  let setItem: ReturnType<typeof vi.spyOn>;
  beforeEach(() => {
    window.history.replaceState(null, "", `/activate#token=${TOKEN}`);
    setItem = vi.spyOn(Storage.prototype, "setItem");
  });
  afterEach(() => vi.restoreAllMocks());

  it("keeps the token, scrubs the address bar and never stores it", async () => {
    renderActivation();
    expect(await screen.findByRole("heading", { name: "Activate your account" })).toBeInTheDocument();
    expect(screen.queryByText("Activation link not found")).not.toBeInTheDocument();
    await waitFor(() => expect(window.location.hash).toBe(""));
    expect(window.location.href).not.toContain(TOKEN);
    expect(setItem).not.toHaveBeenCalled();
  });

  it.each([
    ["admin", "admin portal"],
    ["department", "department portal"],
  ] as const)("activates and routes a %s account to its portal", async (portal, label) => {
    const activate = vi.spyOn(authService, "activate").mockResolvedValue({ portal });
    renderActivation();
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("New password"), "violet-harbour-lantern-2026");
    await user.type(screen.getByLabelText("Repeat password"), "violet-harbour-lantern-2026");
    await user.click(screen.getByRole("button", { name: "Activate account" }));
    expect(activate).toHaveBeenCalledWith(TOKEN, "violet-harbour-lantern-2026");
    expect(await screen.findByText(`${label}: Account activated. Sign in with your new password.`)).toBeInTheDocument();
  });

  it("shows the not-found state only when the link has no token", () => {
    window.history.replaceState(null, "", "/activate");
    renderActivation();
    expect(screen.getByText("Activation link not found")).toBeInTheDocument();
  });
});