import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/services/apiClient";
import { incidentsService } from "@/services/incidentsService";
import type { Candidate, ComplaintBrief } from "@/types";

import { CandidateBreakdown, ComponentRow, DecisionPanel } from "./CorrelationWorkspace";

const brief = (reference: string, domain: string): ComplaintBrief => ({
  reference, status: "awaiting_review", ai_status: "complete", domain, description_excerpt: "Synthetic test report",
  received_at: "2026-12-01T10:00:00Z", latitude: 13.0827, longitude: 80.2707, gps_accuracy_m: 8,
});

function candidate(overrides: Partial<Candidate> = {}): Candidate {
  return {
    id: "11111111-2222-3333-4444-555555555555", status: "proposed",
    complaint: brief("CS-2026-AAAA", "water_supply"), related_complaint: brief("CS-2026-BBBB", "roads"),
    complaint_incident_reference: null, related_incident_reference: null, total_score: 0.62,
    components: {
      spatial: { score: 0.8, weight: 0.3, missing: false, explanation: "20 m apart.", evidence: { distance_m: 20 } },
      dependency: { score: 0.7, weight: 0.3, missing: false, explanation: "water_supply MAY_RELATE_TO roads.", evidence: {} },
      semantic: { score: null, weight: 0.25, missing: true, explanation: "Text embedding unavailable; counted as 0.", evidence: {} },
      temporal: { score: 0.9, weight: 0.1, missing: false, explanation: "Reported 2.0 h apart.", evidence: {} },
      history: { score: null, weight: 0.05, missing: true, explanation: "No prior nearby incidents.", evidence: {} },
    },
    missing: ["semantic", "history"], best_domains: ["water_supply", "roads"], eligible: true, auto_eligible: false,
    cross_category: true, requires_supervisor: true, distance_m: 20, engine_version: "corr-1", rules_version: "2026.12-r1",
    decided_at: null, decision_reason: null, created_at: "2026-12-01T11:00:00Z",
    note: "Scores are heuristics, not probabilities.", ...overrides,
  };
}

afterEach(() => vi.restoreAllMocks());

describe("ComponentRow", () => {
  it("flags missing components instead of drawing a score", () => {
    render(<ul><ComponentRow label="Text similarity" core component={candidate().components.semantic} /></ul>);
    const row = screen.getByRole("listitem", { name: "Text similarity" });
    expect(within(row).getByText("missing — not counted as evidence")).toBeInTheDocument();
    expect(within(row).getByText(/Counted as 0 while keeping its weight/)).toBeInTheDocument();
    expect(within(row).queryByText(/\/100/)).not.toBeInTheDocument();
    expect(within(row).getByText("Weight 25%")).toBeInTheDocument();
  });

  it("renders present scores with weight and evidence", () => {
    render(<ul><ComponentRow label="Spatial proximity" core component={candidate().components.spatial} /></ul>);
    const row = screen.getByRole("listitem", { name: "Spatial proximity" });
    expect(within(row).getByText("80/100")).toBeInTheDocument();
    expect(within(row).getByText("Weight 30%")).toBeInTheDocument();
    expect(within(row).getByText("distance m")).toBeInTheDocument();
  });
});

describe("CandidateBreakdown", () => {
  it("shows every component, versions and the heuristic note", () => {
    render(<MemoryRouter><CandidateBreakdown candidate={candidate()} role="supervisor" base="/official" onDecided={() => undefined} /></MemoryRouter>);
    expect(screen.getAllByText("missing — not counted as evidence")).toHaveLength(2);
    expect(screen.getByText(/Excluded from the total/)).toBeInTheDocument();
    expect(screen.getByText("Scores are heuristics, not probabilities.")).toBeInTheDocument();
    expect(screen.getByText(/Engine corr-1 · dependency rules 2026.12-r1/)).toBeInTheDocument();
  });
});

describe("DecisionPanel", () => {
  it("blocks approval until a reason is entered", async () => {
    const approve = vi.spyOn(incidentsService, "approve");
    render(<DecisionPanel candidate={candidate({ cross_category: false, requires_supervisor: false })} role="official" onDecided={() => undefined} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /Approve grouping/ }));
    expect(approve).not.toHaveBeenCalled();
    expect(screen.getByText("A reason is required.")).toBeInTheDocument();
    expect(screen.getByLabelText("Decision reason")).toHaveAttribute("aria-invalid", "true");

    await user.type(screen.getByLabelText("Decision reason"), "   ");
    await user.click(screen.getByRole("button", { name: /Reject/ }));
    expect(approve).not.toHaveBeenCalled();
  });

  it("submits a trimmed reason and reports the incident", async () => {
    const approve = vi.spyOn(incidentsService, "approve").mockResolvedValue({
      candidate: candidate({ status: "approved" }), incident_reference: "INC-2026-7KQ4M2XA", created_incident: true, note: "",
    });
    const onDecided = vi.fn();
    render(<DecisionPanel candidate={candidate()} role="supervisor" onDecided={onDecided} />);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Decision reason"), " Same water main ");
    await user.click(screen.getByRole("button", { name: /Approve grouping/ }));
    expect(approve).toHaveBeenCalledWith(candidate().id, "Same water main");
    expect(onDecided).toHaveBeenCalledWith(expect.stringContaining("INC-2026-7KQ4M2XA"), "INC-2026-7KQ4M2XA");
  });

  it("explains 403 and 409 server errors", async () => {
    vi.spyOn(incidentsService, "approve")
      .mockRejectedValueOnce(new ApiError(403, "FORBIDDEN", "Cross-category decisions need a supervisor."))
      .mockRejectedValueOnce(new ApiError(409, "CONFLICT", "The candidate has already been decided."));
    render(<DecisionPanel candidate={candidate()} role="supervisor" onDecided={() => undefined} />);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Decision reason"), "Related");
    await user.click(screen.getByRole("button", { name: /Approve grouping/ }));
    expect(await screen.findByText(/Not permitted: cross-category decisions/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Approve grouping/ }));
    expect(await screen.findByText(/Conflict: The candidate has already been decided/)).toBeInTheDocument();
  });

  it("hides decision controls from officials on cross-category proposals", () => {
    render(<DecisionPanel candidate={candidate()} role="official" onDecided={() => undefined} />);
    expect(screen.getByText(/Only a supervisor of an involved department or an administrator/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve grouping/ })).not.toBeInTheDocument();
  });
});
