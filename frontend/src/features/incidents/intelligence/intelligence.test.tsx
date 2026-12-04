import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { incidentsService } from "@/services/incidentsService";
import { intelligenceService } from "@/services/intelligenceService";
import type { GraphResponse, IntelligenceSummary } from "@/types/intelligence";

import IntelligenceGraph from "./IntelligenceGraph";
import { IntelligenceSummaryPanel } from "./IntelligenceSummary";
import { PriorityBreakdown, RisksList } from "./IntelligenceViews";
import { IntelligenceWorkspace } from "./IntelligenceWorkspace";

// jsdom has no layout engine; render React Flow children as plain nodes.
vi.mock("@xyflow/react", () => ({
  ReactFlow: ({ nodes, children }: { nodes: { id: string; data: { node: { label: string } } }[]; children: ReactNode }) => (
    <div data-testid="flow">{nodes.map((n) => <span key={n.id}>flow:{n.data.node.label}</span>)}{children}</div>
  ),
  Background: () => null,
  Controls: () => null,
  Handle: () => null,
  MarkerType: { ArrowClosed: "arrowclosed" },
  Position: { Left: "left", Right: "right" },
}));

const summary = (overrides: Partial<IntelligenceSummary> = {}): IntelligenceSummary => ({
  incident_reference: "INC-2026-TEST0001", state: "complete", version: 1, latest_version: 1, is_stale: false,
  stale_reasons: [], job_status: null, trigger: "membership_change", generated_at: "2026-12-01T00:00:00Z",
  model_name: "openai/gpt-oss-20b", prompt_version: "incident-reasoning-v1", graph_version: "1:abc", knowledge_version: "i1",
  error_code: null, counts: { observations: 2, citations: 2, graph_edges: 3, hypotheses: 1, risks: 1, candidate_risks: 1 },
  top_hypotheses: [{ title: "Leaking pipe joint", evidence_strength: "moderate" }],
  priority: { score: 64.2, band: "high", override: false, safety_message: null, label: "Heuristic priority, not an official commitment" },
  limitations: [], notes: ["AI-assisted analysis is advisory."], ...overrides,
});

const graph: GraphResponse = {
  incident_reference: "INC-2026-TEST0001", version: 1, state: "complete", graph_version: "1:abc",
  nodes: [
    { id: "obs:O1", kind: "observation", label: "CS-2026-0000001", detail: { domain: "water_supply" } },
    { id: "symptom:water_leak", kind: "symptom", label: "water leak", detail: {} },
    { id: "failure_mechanism:joint", kind: "failure_mechanism", label: "Pipe joint failure", detail: {} },
    { id: "hyp:1", kind: "hypothesis", label: "Leaking pipe joint", detail: {} },
  ],
  edges: [
    { id: "obs:O1->symptom:water_leak", source: "obs:O1", target: "symptom:water_leak", kind: "observed", edge_type: null, citation_id: null, verification_status: null, detail: {} },
    { id: "e-001", source: "failure_mechanism:joint", target: "symptom:water_leak", kind: "knowledge", edge_type: "MAY_CAUSE", citation_id: "G1", verification_status: "source_supported", detail: { conditions: ["joint deterioration"], excerpt: "commonly traced to joint failure" } },
  ],
};

const renderAt = (ui: ReactNode, path = "/official/incidents/INC-2026-TEST0001") =>
  render(<MemoryRouter initialEntries={[path]}><Routes><Route path="/official/incidents/:reference" element={ui} /><Route path="/official/incidents/:reference/intelligence/:tab" element={ui} /></Routes></MemoryRouter>);

describe("IntelligenceSummaryPanel", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows priority, hypothesis labels and links for a complete result", async () => {
    vi.spyOn(intelligenceService, "summary").mockResolvedValue(summary());
    renderAt(<IntelligenceSummaryPanel reference="INC-2026-TEST0001" base="/official" />);
    expect(await screen.findByText("Leaking pipe joint")).toBeInTheDocument();
    expect(screen.getByText("Unverified — field inspection required")).toBeInTheDocument();
    expect(screen.getByText("Heuristic priority, not an official commitment")).toBeInTheDocument();
    expect(screen.getByText(/high · 64.2\/100/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /View Incident Analysis/ }))
      .toHaveAttribute("href", "/official/incidents/INC-2026-TEST0001/analysis");
    expect(screen.getByText(/generated/)).toBeInTheDocument();
  });

  it.each([
    ["none", /No analysis yet/],
    ["pending", /is queued/],
    ["insufficient_evidence", /More investigation needed/],
    ["provider_failed", /did not respond in time/],
    ["failed", /Analysis failed/],
  ] as const)("renders the %s state", async (state, text) => {
    vi.spyOn(intelligenceService, "summary").mockResolvedValue(summary({
      state, version: state === "none" || state === "pending" ? null : 1, job_status: state === "pending" ? "queued" : null,
      top_hypotheses: [], error_code: state.includes("failed") ? "provider_timeout" : null,
    }));
    renderAt(<IntelligenceSummaryPanel reference="INC-2026-TEST0001" base="/official" />);
    expect(await screen.findByText(text)).toBeInTheDocument();
  });

  it("explains a rate-limited provider failure and that retries stopped", async () => {
    vi.spyOn(intelligenceService, "summary").mockResolvedValue(summary({
      state: "provider_failed", version: 1, job_status: null, top_hypotheses: [], error_code: "provider_rate_limited",
    }));
    renderAt(<IntelligenceSummaryPanel reference="INC-2026-TEST0001" base="/official" />);
    expect(await screen.findByText(/rate limit was reached/)).toBeInTheDocument();
    expect(screen.getByText(/Automatic retries stopped/)).toBeInTheDocument();
  });
  it("shows the stale banner and safety override", async () => {
    vi.spyOn(intelligenceService, "summary").mockResolvedValue(summary({
      is_stale: true, stale_reasons: ["membership_changed"],
      priority: { score: 40, band: "critical", override: true, safety_message: "Keep away from the hazard and contact emergency or utility services.", label: "" },
    }));
    renderAt(<IntelligenceSummaryPanel reference="INC-2026-TEST0001" base="/official" />);
    expect(await screen.findByText(/complaints were added or removed/)).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Keep away from the hazard");
  });

  it("requires a reason before queueing a reanalysis", async () => {
    vi.spyOn(intelligenceService, "summary").mockResolvedValue(summary());
    const generate = vi.spyOn(intelligenceService, "generate").mockResolvedValue({ incident_reference: "INC-2026-TEST0001", version: 2, job_status: "queued" });
    renderAt(<IntelligenceSummaryPanel reference="INC-2026-TEST0001" base="/official" />);
    await userEvent.click(await screen.findByRole("button", { name: /Request reanalysis/ }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Queue reanalysis" }));
    expect(within(dialog).getByText("A reason is required.")).toBeInTheDocument();
    expect(generate).not.toHaveBeenCalled();
    await userEvent.type(within(dialog).getByRole("textbox"), "New water main report");
    await userEvent.click(within(dialog).getByRole("button", { name: "Queue reanalysis" }));
    await waitFor(() => expect(generate).toHaveBeenCalledWith("INC-2026-TEST0001", "New water main report"));
  });

  it("disables reanalysis while a job is active", async () => {
    vi.spyOn(intelligenceService, "summary").mockResolvedValue(summary({ job_status: "running" }));
    renderAt(<IntelligenceSummaryPanel reference="INC-2026-TEST0001" base="/official" />);
    expect(await screen.findByRole("button", { name: /Request reanalysis/ })).toBeDisabled();
  });
});

describe("IntelligenceGraph", () => {
  it("renders the legend, nodes and the selected node details", async () => {
    render(<IntelligenceGraph graph={graph} />);
    expect(screen.getByRole("list", { name: "Graph legend" })).toHaveTextContent("AI suggestion (unverified)");
    expect(screen.getByRole("list", { name: "Node types" })).toHaveTextContent("Suspected cause");
    expect(screen.getByRole("region", { name: "How to read this graph" })).toHaveTextContent("None of them is a confirmed cause");
    expect(screen.getByText("flow:Pipe joint failure")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Possible cause: Pipe joint failure/ }));
    const panel = screen.getByRole("complementary", { name: "Selected node details" });
    expect(panel).toHaveTextContent("MAY_CAUSE · G1");
    expect(panel).toHaveTextContent("joint deterioration");
    expect(panel).toHaveTextContent("commonly traced to joint failure");
  });

  it("filters nodes by kind", async () => {
    render(<IntelligenceGraph graph={graph} />);
    await userEvent.click(screen.getByRole("button", { name: "Future risks" }));
    expect(screen.queryByText("flow:CS-2026-0000001")).not.toBeInTheDocument();
    expect(screen.getByText("flow:Pipe joint failure")).toBeInTheDocument();
  });

  it("shows an empty state without nodes", () => {
    render(<IntelligenceGraph graph={{ ...graph, nodes: [], edges: [] }} />);
    expect(screen.getByText("No graph for this result")).toBeInTheDocument();
  });
});

describe("Risks and priority", () => {
  it("labels risks as conditional scenarios and shows missing priority signals", () => {
    render(
      <>
        <RisksList items={[{
          candidate_ref: "R1", selected_by_model: true, consequence: "Road sub-base cavity", affected_infrastructure: [],
          edge_ids: ["e-002"], triggering_conditions: ["leak continues"], citation_refs: [], summary: "If the leak continues…",
          severity: "high", severity_cap: "high", uncertainty: "high", uncertainty_note: "", recommended_action: "Inspect pavement.",
          label: "Scenario-based conditional risk, not a forecast or probability",
        }]} />
        <PriorityBreakdown priority={{
          score: 64.2, band: "high", computed_band: "high", missing_signals: ["affected_population"], override: null,
          rules_version: "2026.12-s1", label: "Heuristic priority, not an official commitment",
          components: {
            severity: { score: 0.8, weight: 0.25, kind: "core", missing: false, evidence: ["water_supply"] },
            affected_population: { score: null, weight: 0.1, kind: "optional", missing: true, evidence: [] },
          },
        }} />
      </>,
    );
    expect(screen.getByText(/Scenario-based conditional risk, not a forecast or probability/)).toBeInTheDocument();
    expect(screen.getByText("Severity high")).toBeInTheDocument();
    expect(screen.getByText("Missing")).toBeInTheDocument();
    expect(screen.getByText(/Missing signals: People affected/)).toBeInTheDocument();
    expect(screen.getByText("Severity: high")).toBeInTheDocument();
    expect(screen.getByText(/Heuristic priority, not an official commitment/)).toBeInTheDocument();
  });
});

describe("IntelligenceWorkspace", () => {
  afterEach(() => vi.restoreAllMocks());

  it("loads the hypotheses tab from the API", async () => {
    vi.spyOn(intelligenceService, "summary").mockResolvedValue(summary());
    const hyps = vi.spyOn(intelligenceService, "hypotheses").mockResolvedValue({
      incident_reference: "INC-2026-TEST0001", version: 1, state: "complete", notes: [],
      items: [{ index: 1, title: "Leaking pipe joint", mechanism: "May be contributing, subject to field inspection: a joint may leak.",
        evidence_strength: "moderate", verification_status: "unverified_hypothesis", badge: "Unverified — field inspection required",
        observation_refs: [], edge_refs: [{ citation_id: "G1", underlying_id: "e-001", label: "joint MAY_CAUSE leak", detail: {} }],
        citation_refs: [], contradicting_evidence: [], missing_evidence: ["Valve inspection"], recommended_inspections: [] }],
    });
    renderAt(<IntelligenceWorkspace />, "/official/incidents/INC-2026-TEST0001/intelligence/hypotheses");
    expect(await screen.findByText("Possible cause 1: Leaking pipe joint")).toBeInTheDocument();
    expect(hyps).toHaveBeenCalledWith("INC-2026-TEST0001", 1);
    expect(screen.getByText(/G1 · joint MAY_CAUSE leak/)).toBeInTheDocument();
  });

  it("shows evidence with members and citations", async () => {
    vi.spyOn(intelligenceService, "summary").mockResolvedValue(summary());
    vi.spyOn(incidentsService, "complaints").mockResolvedValue([]);
    vi.spyOn(intelligenceService, "citations").mockResolvedValue({
      incident_reference: "INC-2026-TEST0001", version: 1, state: "complete", retrieval_status: "ok", note: "Short quotations.",
      items: [{ citation_id: "C1", chunk_id: "kc_x", source_id: "s", title: "Synthetic manual", publisher: "Pub", url: null, domain: "water_supply",
        section_path: "Leakage", page_start: 12, page_end: 13, excerpt: "joint failure", licensing_note: null, cited_by: ["Hypothesis 1"] }],
    });
    renderAt(<IntelligenceWorkspace />, "/official/incidents/INC-2026-TEST0001/intelligence/evidence");
    expect(await screen.findByText("C1 · Synthetic manual")).toBeInTheDocument();
    expect(screen.getByText(/pp. 12–13/)).toBeInTheDocument();
    expect(screen.getByText("Cited by: Hypothesis 1")).toBeInTheDocument();
  });

  it("shows the API error for an out-of-scope incident", async () => {
    const { ApiError } = await import("@/services/apiClient");
    vi.spyOn(intelligenceService, "summary").mockRejectedValue(new ApiError(404, "NOT_FOUND", "Incident not found."));
    renderAt(<IntelligenceWorkspace />, "/official/incidents/INC-2026-TEST0001/intelligence/graph");
    expect(await screen.findByText(/Not found in your department scope/)).toBeInTheDocument();
  });
});
