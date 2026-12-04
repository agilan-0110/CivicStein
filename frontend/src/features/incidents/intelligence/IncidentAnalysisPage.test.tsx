import { render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { describeSignal, signalStrength } from "@/features/incidents/signals";
import { incidentsService } from "@/services/incidentsService";
import { intelligenceService } from "@/services/intelligenceService";
import type { Candidate, ComplaintBrief, IncidentDetail } from "@/types";
import type { IntelligenceSummary } from "@/types/intelligence";

import { IncidentAnalysisPage } from "./IncidentAnalysisPage";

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

const REF = "INC-2026-TEST0001";

const summary = (overrides: Partial<IntelligenceSummary> = {}): IntelligenceSummary => ({
  incident_reference: REF, state: "complete", version: 1, latest_version: 1, is_stale: false, stale_reasons: [], job_status: null,
  trigger: "membership_change", generated_at: "2026-12-01T00:00:00Z", model_name: "openai/gpt-oss-20b", prompt_version: "v1",
  graph_version: "1:abc", knowledge_version: "i1", error_code: null,
  counts: { observations: 2, citations: 1, graph_edges: 1, hypotheses: 1, risks: 1, candidate_risks: 1 },
  top_hypotheses: [{ title: "Leaking pipe joint", evidence_strength: "moderate" }],
  priority: { score: 64.2, band: "high", override: false, safety_message: null, label: "" },
  limitations: [], notes: [], ...overrides,
});

const brief = (reference: string, domain: string, received_at: string): ComplaintBrief => ({
  reference, status: "in_incident", ai_status: "complete", domain, description_excerpt: `SYNTHETIC ${domain} report`, received_at,
  latitude: 13.06, longitude: 80.24, gps_accuracy_m: 8, distance_from_centroid_m: 12,
});

const detail = (overrides: Partial<IncidentDetail> = {}): IncidentDetail => ({
  reference: REF, status: "open", title: "Water leak and road damage", domains: ["water_supply", "roads"], primary_domain: "water_supply",
  centroid_latitude: 13.06, centroid_longitude: 80.24, active_complaints: 2, merged_into_reference: null, created_by_type: "staff",
  created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z", pending_candidates: 0, note: "Grouping organises related reports.",
  complaints: [
    { ...brief("CS-2026-AAAA0001", "water_supply", "2026-12-01T08:00:00Z"), membership_source: "approved", joined_at: "2026-12-01T09:00:00Z" },
    { ...brief("CS-2026-AAAA0002", "roads", "2026-12-01T10:00:00Z"), membership_source: "approved", joined_at: "2026-12-01T11:00:00Z" },
  ],
  ...overrides,
});

const candidate: Candidate = {
  id: "11111111-2222-3333-4444-555555555555", status: "approved",
  complaint: brief("CS-2026-AAAA0002", "roads", "2026-12-01T10:00:00Z"),
  related_complaint: brief("CS-2026-AAAA0001", "water_supply", "2026-12-01T08:00:00Z"),
  complaint_incident_reference: REF, related_incident_reference: REF, total_score: 0.72,
  components: {
    spatial: { score: 0.8, weight: 0.3, missing: false, explanation: "20 m apart; 0 m GPS-accuracy allowance.", evidence: { distance_m: 20, radius_m: 100 } },
    dependency: { score: 0.7, weight: 0.3, missing: false, explanation: "Best candidate relationship water_supply MAY_RELATE_TO roads.", evidence: { best_domains: ["water_supply", "roads"] } },
    semantic: { score: 0.5, weight: 0.25, missing: false, explanation: "Text cosine similarity 0.71.", evidence: { cosine: 0.71 } },
    temporal: { score: 0.9, weight: 0.1, missing: false, explanation: "Reported 2.0 h apart.", evidence: { hours_apart: 2 } },
    history: { score: null, weight: 0.05, missing: true, explanation: "No prior nearby incidents.", evidence: {} },
  },
  missing: ["history"], best_domains: ["water_supply", "roads"], eligible: true, auto_eligible: false, cross_category: true,
  requires_supervisor: true, distance_m: 20, engine_version: "corr-1", rules_version: "2026.12-r1", decided_at: null,
  decision_reason: null, created_at: "2026-12-01T10:05:00Z", note: "Scores are heuristics, not probabilities.",
};

function mockApi(s: IntelligenceSummary = summary(), d: IncidentDetail = detail()) {
  vi.spyOn(intelligenceService, "summary").mockResolvedValue(s);
  vi.spyOn(incidentsService, "get").mockResolvedValue(d);
  vi.spyOn(incidentsService, "candidates").mockResolvedValue([candidate]);
  vi.spyOn(intelligenceService, "graph").mockResolvedValue({
    incident_reference: REF, version: 1, state: "complete", graph_version: "1:abc",
    nodes: [
      { id: "obs:O1", kind: "observation", label: "CS-2026-AAAA0001", detail: { domain: "water_supply" } },
      { id: "symptom:water_leak", kind: "symptom", label: "Water surfacing on road", detail: {} },
    ],
    edges: [{ id: "obs:O1->symptom:water_leak", source: "obs:O1", target: "symptom:water_leak", kind: "observed", edge_type: null, citation_id: null, verification_status: null, detail: {} }],
  });
  vi.spyOn(intelligenceService, "hypotheses").mockResolvedValue({
    incident_reference: REF, version: 1, state: "complete", notes: [],
    items: [{ index: 1, title: "Leaking pipe joint", mechanism: "A joint may leak, subject to field inspection.", evidence_strength: "moderate",
      verification_status: "unverified_hypothesis", badge: "Unverified — field inspection required", observation_refs: [], edge_refs: [],
      citation_refs: [], contradicting_evidence: [], missing_evidence: [], recommended_inspections: ["Leak detection survey at the joint."] }],
  });
  vi.spyOn(intelligenceService, "risks").mockResolvedValue({
    incident_reference: REF, version: 1, state: "complete", rules_version: "r1", label: "",
    items: [{ candidate_ref: "R1", selected_by_model: true, consequence: "Road sub-base weakening", affected_infrastructure: [], edge_ids: ["e-002"],
      triggering_conditions: ["leak continues"], citation_refs: [], summary: "If the leak continues the road may weaken.", severity: "high",
      severity_cap: "high", uncertainty: "high", uncertainty_note: "", recommended_action: "Inspect the pavement.", label: "" }],
  });
  vi.spyOn(intelligenceService, "priority").mockResolvedValue({
    incident_reference: REF, version: 1, state: "complete", label: "",
    priority: { score: 64.2, band: "high", computed_band: "high", missing_signals: [], override: null, rules_version: "s1", label: "",
      components: { severity: { score: 0.8, weight: 0.25, kind: "core", missing: false, evidence: ["visible hazard reported"] } } },
  });
  vi.spyOn(intelligenceService, "citations").mockResolvedValue({
    incident_reference: REF, version: 1, state: "complete", retrieval_status: "ok", note: "Short quotations and paraphrased summaries.",
    items: [{ citation_id: "C1", chunk_id: "kc_x", source_id: "s", title: "Synthetic manual", publisher: "Pub", url: null, domain: "water_supply",
      section_path: "Leakage", page_start: 12, page_end: 12, excerpt: "joint failure", licensing_note: null, cited_by: ["Hypothesis 1"] }],
  });
}

const renderPage = (path = `/official/incidents/${REF}/analysis`) =>
  render(<MemoryRouter initialEntries={[path]}><Routes><Route path="/official/incidents/:reference/analysis" element={<IncidentAnalysisPage />} /></Routes></MemoryRouter>);

describe("IncidentAnalysisPage", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows incident navigation and every analysis section in plain language", async () => {
    mockApi();
    renderPage();
    expect(await screen.findByText("Possible cause 1: Leaking pipe joint")).toBeInTheDocument();
    const tabs = screen.getByRole("navigation", { name: "Incident sections" });
    expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Overview", "Incident Analysis", "Repair Plan", "Closure"]);
    expect(within(tabs).getByRole("link", { name: "Incident Analysis" })).toHaveAttribute("aria-current", "page");
    expect(within(tabs).getByRole("link", { name: "Repair Plan" })).toHaveAttribute("href", `/official/incidents/${REF}/repair`);
    for (const title of ["What happened?", "Why might these reports be connected?", "Possible underlying causes", "How problems are connected",
      "Potential future risks", "Priority and its explanation", "Supporting engineering references", "Recommended next actions"]) {
      expect(screen.getByRole("heading", { level: 2, name: title })).toBeInTheDocument();
    }
    expect(screen.getByText(/2 citizen reports about Water Supply, Roads/)).toBeInTheDocument();
    expect(screen.getByText("Water surfacing on road")).toBeInTheDocument();
    expect(screen.getByText("About 20 m apart, inside the 100 m search area.")).toBeInTheDocument();
    expect(screen.getByText("Reported 2 hours apart.")).toBeInTheDocument();
    expect(screen.getByText(/Water Supply and Roads infrastructure can affect each other/)).toBeInTheDocument();
    expect(screen.getByText(/Strength of connection:/)).toBeInTheDocument();
    // Engineering terms and numbers stay in collapsed Technical details.
    const technical = screen.getAllByText(/^Spatial proximity/);
    expect(technical.length).toBeGreaterThan(0);
    for (const el of technical) expect(el.closest("details")).not.toBeNull();
    expect(screen.getByText("Leak detection survey at the joint.", { selector: "ol span" })).toBeInTheDocument();
    expect(screen.getByText("Inspect the pavement.", { selector: "ol span" })).toBeInTheDocument();
    expect(screen.getByText("C1 · Synthetic manual")).toBeInTheDocument();
    expect(screen.getByText(/generated/)).toBeInTheDocument();
  });

  it("explains a stale analysis and how to request an update", async () => {
    mockApi(summary({ is_stale: true, stale_reasons: ["graph_version_changed"] }));
    renderPage();
    expect(await screen.findByText(/This analysis may be out of date/)).toBeInTheDocument();
    expect(screen.getByText(/engineering relationships it relies on were updated/)).toBeInTheDocument();
    expect(screen.getByText(/can use/)).toHaveTextContent("Request reanalysis");
    expect(screen.getByRole("button", { name: /Request reanalysis/ })).toBeEnabled();
  });

  it("hides repair tabs and reanalysis for a merged incident", async () => {
    mockApi(summary(), detail({ status: "merged", merged_into_reference: "INC-2026-TEST0002" }));
    renderPage();
    const tabs = await screen.findByRole("navigation", { name: "Incident sections" });
    await screen.findByText(/This incident is merged/);
    expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Overview", "Incident Analysis"]);
    expect(screen.queryByRole("button", { name: /Request reanalysis/ })).not.toBeInTheDocument();
  });
});

describe("plain-language signals", () => {
  it("describes missing and present signals without numbers", () => {
    expect(describeSignal("history", { score: null, weight: 0.05, missing: true, explanation: null, evidence: {} }))
      .toMatch(/left out, not counted against/);
    expect(describeSignal("semantic", { score: 0.8, weight: 0.25, missing: false, explanation: null, evidence: {} }))
      .toBe("The descriptions are very similar.");
    expect(describeSignal("dependency", { score: 0.9, weight: 0.3, missing: false, explanation: null, evidence: { best_domains: ["roads", "roads"] } }))
      .toBe("Both reports concern Roads.");
    expect(signalStrength({ score: 0.2, weight: 0.3, missing: false, explanation: null, evidence: {} })).toBe("Weak");
    expect(signalStrength(undefined)).toBe("Not available");
  });
});
