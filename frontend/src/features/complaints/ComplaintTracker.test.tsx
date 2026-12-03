import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CitizenReportDetail } from "@/features/citizen/MyReports";
import { complaintsService } from "@/services/complaintsService";
import type { ComplaintDetail } from "@/types";

import { TrackPage } from "./TrackPage";

const NOTE = "Your report has been grouped with related reports for coordinated review. Grouping does not confirm a cause.";

function detail(overrides: Partial<ComplaintDetail> = {}): ComplaintDetail {
  return {
    reference: "CS-2026-AAAA1111", status: "awaiting_review", ai_status: "complete",
    description: "Synthetic test report: water leaking onto the road.", preliminary_categories: [], landmark: null,
    received_at: "2026-12-01T10:00:00Z", submission_type: "citizen", description_language: "en",
    latitude: 13.0827, longitude: 80.2707, gps_accuracy_m: 8, location_source: "device", captured_at: null,
    safety_exception_reason: null, ai_consent: false, verification_flags: {}, history: [], evidence: [],
    ai: { transcript: null, vision: null, classification: null, steps: {} }, ...overrides,
  };
}

function renderCitizen() {
  render(
    <MemoryRouter initialEntries={["/citizen/reports/CS-2026-AAAA1111"]}>
      <Routes><Route path="/citizen/reports/:reference" element={<CitizenReportDetail />} /></Routes>
    </MemoryRouter>,
  );
}

async function renderGuest() {
  render(<MemoryRouter><TrackPage /></MemoryRouter>);
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Reference"), "cs-2026-aaaa1111");
  await user.type(screen.getByLabelText("Tracking credential"), "synthetic-guest-credential");
  await user.click(screen.getByRole("button", { name: "Track report" }));
}

afterEach(() => vi.restoreAllMocks());

describe("incident reference in tracking", () => {
  it("shows the linked incident to the signed-in owner", async () => {
    const get = vi.spyOn(complaintsService, "get").mockResolvedValue(detail({ incident_reference: "INC-2026-7KQ4M2XA" }));
    renderCitizen();
    const section = await screen.findByRole("region", { name: "Linked to incident INC-2026-7KQ4M2XA" });
    expect(section).toHaveTextContent(NOTE);
    expect(section.querySelector("a")).toBeNull();
    expect(get).toHaveBeenCalledWith("CS-2026-AAAA1111", undefined);
  });

  it("shows nothing for the signed-in owner when not grouped", async () => {
    vi.spyOn(complaintsService, "get").mockResolvedValue(detail({ incident_reference: null }));
    renderCitizen();
    expect(await screen.findByText("CS-2026-AAAA1111")).toBeInTheDocument();
    expect(screen.queryByText(/Linked to incident/)).not.toBeInTheDocument();
    expect(screen.queryByText(NOTE)).not.toBeInTheDocument();
  });

  it("shows the linked incident on guest tracking", async () => {
    const get = vi.spyOn(complaintsService, "get").mockResolvedValue(
      detail({ submission_type: "guest", incident_reference: "INC-2026-7KQ4M2XA" }),
    );
    await renderGuest();
    const section = await screen.findByRole("region", { name: "Linked to incident INC-2026-7KQ4M2XA" });
    expect(section).toHaveTextContent(NOTE);
    expect(section.querySelector("a")).toBeNull();
    expect(get).toHaveBeenCalledWith("CS-2026-AAAA1111", "synthetic-guest-credential");
  });

  it("shows nothing on guest tracking when the field is absent", async () => {
    vi.spyOn(complaintsService, "get").mockResolvedValue(detail({ submission_type: "guest" }));
    await renderGuest();
    expect(await screen.findByText("CS-2026-AAAA1111")).toBeInTheDocument();
    expect(screen.queryByText(/Linked to incident/)).not.toBeInTheDocument();
  });
});
