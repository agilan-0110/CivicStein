import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { incidentsService } from "@/services/incidentsService";
import type { StaffOverview } from "@/types";

import { OfficialOverview } from "./OfficialOverview";

vi.mock("@/features/auth/AuthContext", () => ({
  useAuth: () => ({
    status: "authenticated",
    user: { id: "u1", email: "o@example.org", display_name: "Test Official", role: "official", department_id: "d1",
      department_name: "Water Supply", preferred_language: "en", is_active: true, activation_pending: false, created_at: "" },
  }),
}));

const counts = (overrides: Partial<StaffOverview> = {}): StaffOverview => ({
  active_incidents: 0, complaints_in_active_incidents: 0, pending_proposals: 0, pending_cross_category: 0,
  auto_grouped: 0, approved: 0, rejected: 0, scope: "department:water_supply", ...overrides,
});

const renderOverview = () => render(<MemoryRouter initialEntries={["/official"]}><OfficialOverview /></MemoryRouter>);

describe("OfficialOverview", () => {
  afterEach(() => vi.restoreAllMocks());

  it("renders the counts returned by the API and links to pending proposals", async () => {
    vi.spyOn(incidentsService, "overview").mockResolvedValue(counts({
      active_incidents: 3, complaints_in_active_incidents: 7, pending_proposals: 2, pending_cross_category: 1, approved: 4, rejected: 5, auto_grouped: 6,
    }));
    renderOverview();
    expect(await screen.findByTestId("count-Active incidents")).toHaveTextContent("3");
    expect(screen.getByTestId("count-Complaints in active incidents")).toHaveTextContent("7");
    expect(screen.getByTestId("count-Pending cross-category")).toHaveTextContent("1");
    expect(screen.getByTestId("count-Auto-grouped")).toHaveTextContent("6");
    expect(screen.getByTestId("count-Rejected")).toHaveTextContent("5");
    expect(screen.getByRole("link", { name: /Review proposals/ })).toHaveAttribute("href", "/official/correlations");
    expect(screen.queryByText("No incidents yet")).not.toBeInTheDocument();
  });

  it("shows an honest empty state when nothing is grouped", async () => {
    vi.spyOn(incidentsService, "overview").mockResolvedValue(counts());
    renderOverview();
    expect(await screen.findByText("No incidents yet")).toBeInTheDocument();
    expect(screen.getByTestId("count-Active incidents")).toHaveTextContent("0");
    expect(screen.queryByRole("link", { name: /Review proposals/ })).not.toBeInTheDocument();
  });

  it("renders priority band and intelligence state counts from the API", async () => {
    vi.spyOn(incidentsService, "overview").mockResolvedValue(counts({
      active_incidents: 4,
      priority_bands: { critical: 1, high: 2, moderate: 0, low: 0, unscored: 1 },
      intelligence: { none: 1, pending: 0, complete: 2, stale: 1, insufficient_evidence: 0, failed: 0 },
    }));
    renderOverview();
    expect(await screen.findByTestId("band-critical")).toHaveTextContent("1");
    expect(screen.getByTestId("band-high")).toHaveTextContent("2");
    expect(screen.getByTestId("band-unscored")).toHaveTextContent("1");
    expect(screen.getByTestId("intel-complete")).toHaveTextContent("complete 2");
    expect(screen.getByTestId("intel-stale")).toHaveTextContent("may be out of date 1");
    expect(screen.getByRole("link", { name: "View by priority" })).toHaveAttribute("href", "/official/incidents?sort=priority");
  });
  it("shows an error with retry when the API fails", async () => {
    vi.spyOn(incidentsService, "overview").mockRejectedValue(new Error("boom"));
    renderOverview();
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
