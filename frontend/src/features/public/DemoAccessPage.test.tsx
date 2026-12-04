import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AdminLoginPage, CitizenLoginPage, DepartmentLoginPage } from "@/features/auth/LoginPage";

import { DEMO_ROLES, DemoAccessPage } from "./DemoAccessPage";

const { sandboxLogin } = vi.hoisted(() => ({ sandboxLogin: vi.fn() }));
vi.mock("@/features/auth/AuthContext", () => ({
  useAuth: () => ({ login: vi.fn(), sandboxLogin, status: "anonymous", user: null }),
}));

const renderDemo = () =>
  render(
    <MemoryRouter initialEntries={["/demo"]}>
      <Routes>
        <Route path="/demo" element={<DemoAccessPage />} />
        <Route path="/login" element={<CitizenLoginPage />} />
        <Route path="/official/login" element={<DepartmentLoginPage />} />
        <Route path="/admin/login" element={<AdminLoginPage />} />
        <Route path="/citizen" element={<h1>Citizen dashboard</h1>} />
        <Route path="/official" element={<h1>Department dashboard</h1>} />
        <Route path="/admin" element={<h1>Admin dashboard</h1>} />
      </Routes>
    </MemoryRouter>,
  );

describe("DemoAccessPage", () => {
  afterEach(() => vi.restoreAllMocks());

  it("lists the five judge roles with email, copy and portal actions, and no password", () => {
    renderDemo();
    const cards = within(screen.getByRole("list", { name: "Demo roles" })).getAllByRole("listitem");
    expect(cards).toHaveLength(5);
    for (const email of ["judge.citizen@example.com", "judge.roads@example.com", "judge.water@example.com",
      "judge.supervisor@example.com", "judge.admin@example.com"]) {
      expect(screen.getByText(email)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: `Copy email ${email}` })).toBeInTheDocument();
    }
    expect(screen.getAllByRole("button", { name: /^Open .* portal as / })).toHaveLength(5);
    expect(screen.getByText(/Read-only sandbox/)).toBeInTheDocument();
    expect(screen.getByText(/Synthetic data only/)).toBeInTheDocument();
    expect(screen.getByText(/first sign-in after a pause can take about a minute/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Recommended evaluation sequence" })).toBeInTheDocument();
    expect(document.querySelector("input[type=password]")).toBeNull();
    for (const role of DEMO_ROLES) expect(Object.keys(role).some((k) => /pass|secret|token/i.test(k))).toBe(false);
  });

  it.each([
    ["Citizen", "citizen", "citizen", "Citizen dashboard"],
    ["Roads Official", "roads", "official", "Department dashboard"],
    ["Water Supply Official", "water", "official", "Department dashboard"],
    ["Roads Supervisor", "supervisor", "supervisor", "Department dashboard"],
    ["Administrator", "admin", "admin", "Admin dashboard"],
  ])("launches the %s dashboard without credentials", async (title, key, role, heading) => {
    sandboxLogin.mockResolvedValueOnce({ role, sandbox: true });
    renderDemo();
    await userEvent.click(screen.getByRole("button", { name: `Launch Demo as ${title}` }));
    expect(sandboxLogin).toHaveBeenLastCalledWith(key);
    expect(await screen.findByRole("heading", { name: heading })).toBeInTheDocument();
  });

  it("copies the email to the clipboard", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    renderDemo();
    await userEvent.click(screen.getByRole("button", { name: "Copy email judge.water@example.com" }));
    expect(writeText).toHaveBeenCalledWith("judge.water@example.com");
    expect(await screen.findByText("Copied")).toBeInTheDocument();
  });

  it.each([
    ["Citizen", "Citizen portal", "judge.citizen@example.com", "Sign in to CivicStein"],
    ["Roads Supervisor", "Department portal", "judge.supervisor@example.com", "Department sign-in"],
    ["Administrator", "Admin portal", "judge.admin@example.com", "Administrator sign-in"],
  ])("opens the %s portal with only the email prefilled", async (title, portal, email, heading) => {
    renderDemo();
    await userEvent.click(screen.getByRole("button", { name: `Open ${portal} as ${title}` }));
    expect(await screen.findByRole("heading", { name: heading })).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveValue(email);
    expect(screen.getByLabelText("Password")).toHaveValue("");
  });
});
