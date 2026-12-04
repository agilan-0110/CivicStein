import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PublicIncidentDetail } from "@/features/public/PublicIncidentDetail";
import { breadcrumbTrail } from "@/layouts/ConsoleLayout";
import { evidenceForm, publicService, taskQuery, tasksService } from "@/services/tasksService";
import type { GraphTask, PlanStep, PublicIncidentDetail as PublicDetail, TaskDetail as Detail } from "@/types/tasks";

import { layoutTasks } from "./RepairGraphView";
import { withoutSteps } from "./RepairPlanPage";
import { TaskDetail } from "./TaskDetail";

const step = (key: string, deps: string[] = []): PlanStep => ({
  key, department: "roads", task_type: "repair", title: key, description: "", mandatory: true, safety: false,
  conditional: true, priority_band: "high", requires_before: false, requires_after: false,
  depends_on: deps.map((d) => ({ key: d, kind: "mandatory" as const })), source_refs: [],
});

const task = (overrides: Partial<Detail> = {}): Detail => ({
  reference: "TSK-2026-AAAA2222", incident_reference: "INC-2026-BBBB3333", department: "roads", department_name: "Roads",
  title: "Restore damaged pavement after prerequisites", task_type: "repair", priority_band: "high", mandatory: true,
  safety: false, conditional: true, status: "blocked", assigned_to_me: false, assignee_name: null,
  created_at: "2026-12-01T06:00:00Z", updated_at: "2026-12-01T06:00:00Z", sla: null, description: "Patch potholes.",
  requires_before: true, requires_after: true, evidence_exception_reason: null, cancellation_kind: null, status_reason: null,
  work_notes: null, source_refs: [{ kind: "graph_edge", ref: "e-026", source_id: "nrida-sop-pbmc-maintenance", page_start: 22, page_end: 23, label: "REQUIRES" }],
  prerequisites: [{ reference: "TSK-2026-CCCC4444", title: "Inspect pavement", department: "roads", status: "in_progress", kind: "mandatory", satisfied: false }],
  dependents: [], blocked_by: ["TSK-2026-CCCC4444 (Inspect pavement) is in progress"], evidence: [], events: [],
  permissions: { can_act: true, can_manage: false, allowed_actions: ["add_evidence"] },
  assigned_at: null, acknowledged_at: null, started_at: null, submitted_at: null, completed_at: null,
  evidence_note: "Photos, GPS and capture times document the work. They are not proof that a repair is technically complete.",
  ...overrides,
});

const renderAt = (path: string, pattern: string, element: JSX.Element) =>
  render(<MemoryRouter initialEntries={[path]}><Routes><Route path={pattern} element={element} /></Routes></MemoryRouter>);

describe("tasksService helpers", () => {
  it("builds task queries and evidence forms without empty fields", () => {
    expect(taskQuery({ status: "open", incident: " inc-2026-x ", mine: true, page: 2 }))
      .toBe("?status=open&incident=INC-2026-X&mine=true&page=2");
    const form = evidenceForm({ phase: "after", photo: new Blob(["x"]), latitude: 13.1, longitude: 80.2, accuracy: 5, notes: "  " });
    expect(form.get("phase")).toBe("after");
    expect(form.get("latitude")).toBe("13.1");
    expect(form.has("notes")).toBe(false);
    expect(form.has("source_evidence_id")).toBe(false);
  });

  it("removes steps together with the dependency links that point at them", () => {
    const steps = [step("inspect"), step("repair", ["inspect"]), step("verify", ["repair", "inspect"])];
    const out = withoutSteps(steps, new Set(["repair"]));
    expect(out.map((s) => s.key)).toEqual(["inspect", "verify"]);
    expect(out[1].depends_on.map((d) => d.key)).toEqual(["inspect"]);
  });

  it("lays out tasks by stage without overlapping positions", () => {
    const g = (reference: string, stage: number): GraphTask => ({ reference, step_key: reference, title: reference,
      department: "roads", task_type: "repair", status: "pending", mandatory: true, safety: false, conditional: false, stage, blocked_by: [] });
    const pos = layoutTasks([g("B", 0), g("A", 0), g("C", 1)]);
    expect(pos.A).toEqual({ x: 0, y: 0 });
    expect(pos.B).toEqual({ x: 0, y: 150 });
    expect(pos.C.x).toBeGreaterThan(pos.A.x);
  });
});

describe("breadcrumbTrail", () => {
  it("labels fixed route words and keeps references", () => {
    expect(breadcrumbTrail("/official/incidents/INC-2026-AAAA2222/repair", "/official/incidents"))
      .toEqual(["INC-2026-AAAA2222", "Repair plan"]);
    expect(breadcrumbTrail("/official/incidents/INC-2026-AAAA2222/intelligence/risks", "/official/incidents"))
      .toEqual(["INC-2026-AAAA2222", "Incident analysis", "Future risks"]);
    expect(breadcrumbTrail("/official/incidents/INC-2026-AAAA2222/analysis", "/official/incidents"))
      .toEqual(["INC-2026-AAAA2222", "Incident analysis"]);
  });
});

describe("TaskDetail", () => {
  afterEach(() => vi.restoreAllMocks());

  it("explains why a task is blocked, cites its source and offers only permitted actions", async () => {
    vi.spyOn(tasksService, "detail").mockResolvedValue(task());
    renderAt("/official/tasks/TSK-2026-AAAA2222", "/official/tasks/:reference", <TaskDetail />);
    expect(await screen.findByText(/Blocked until: TSK-2026-CCCC4444/)).toBeInTheDocument();
    expect(screen.getByText(/nrida-sop-pbmc-maintenance p\.22/)).toBeInTheDocument();
    expect(screen.getByText(/Required before submission: before and after photo/)).toBeInTheDocument();
    expect(screen.getByText(/not proof that a repair is technically complete/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start work" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Verify" })).not.toBeInTheDocument();
  });

  it("requires a reason before a supervisor can verify", async () => {
    vi.spyOn(tasksService, "detail").mockResolvedValue(task({
      status: "awaiting_verification", blocked_by: [], prerequisites: [],
      permissions: { can_act: true, can_manage: true, allowed_actions: ["verify", "reject", "cancel", "assign"] },
    }));
    vi.spyOn(tasksService, "assignees").mockResolvedValue([]);
    const verify = vi.spyOn(tasksService, "verify").mockResolvedValue(task({ status: "completed" }));
    renderAt("/official/tasks/TSK-2026-AAAA2222", "/official/tasks/:reference", <TaskDetail />);
    await userEvent.click(await screen.findByRole("button", { name: "Verify" }));
    await userEvent.click(screen.getByRole("button", { name: "Verify task" }));
    expect(verify).not.toHaveBeenCalled();
    await userEvent.type(screen.getByRole("textbox"), "Reviewed after photos");
    await userEvent.click(screen.getByRole("button", { name: "Verify task" }));
    expect(verify).toHaveBeenCalledWith("TSK-2026-AAAA2222", "Reviewed after photos");
  });
});

describe("PublicIncidentDetail", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows public-safe progress, the notice and safety advice", async () => {
    const detail: PublicDetail = {
      reference: "INC-2026-BBBB3333", primary_domain: "roads", domains: ["roads", "water_supply"], public_status: "repair_in_progress",
      latitude: 13.083, longitude: 80.271, report_count: 3, progress: [{ department: "Roads", not_started: 1, in_progress: 1, done: 0 }],
      opened_at: "2026-12-01T06:00:00Z", closed_at: null, public_notice: "Road closed near the junction.",
      safety_advice: "Keep away from the hazard and contact emergency or utility services.",
      milestones: [{ code: "reported", label: "Reports grouped into an incident", at: "2026-12-01T06:00:00Z" }],
      disclaimer: "CivicStein is a simulated municipal workflow for demonstration.",
    };
    vi.spyOn(publicService, "incident").mockResolvedValue(detail);
    renderAt("/map/INC-2026-BBBB3333", "/map/:reference", <PublicIncidentDetail />);
    expect(await screen.findByText("Repair in progress")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Road closed near the junction.");
    expect(screen.getByText(/Keep away from the hazard/)).toBeInTheDocument();
    expect(screen.getByText("3 citizen reports · Roads, Water Supply")).toBeInTheDocument();
    expect(screen.getByText(/simulated municipal workflow/)).toBeInTheDocument();
  });
});
