import { CheckCircle2, ShieldAlert, Wand2 } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { EmptyState, ErrorState, InlineAlert, LoadingScreen } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { DOMAINS } from "@/features/domains";
import { IncidentTabs } from "@/features/incidents/IncidentTabs";
import { domainLabel, ReasonDialog, useConsoleBase, workflowErrorMessage } from "@/features/incidents/shared";
import { tasksService } from "@/services/tasksService";
import type { PlanList, PlanStep, RepairGraph, RepairPlan } from "@/types/tasks";

import { TASK_TYPE, verifierText } from "./labels";

const RepairGraphView = lazy(() => import("./RepairGraphView"));

/** Remove steps and every dependency that points at them (client-side adjustment before approval). */
export function withoutSteps(steps: PlanStep[], removed: Set<string>): PlanStep[] {
  return steps.filter((s) => !removed.has(s.key))
    .map((s) => ({ ...s, depends_on: s.depends_on.filter((d) => !removed.has(d.key)) }));
}

function StepCard({ step, stage, removable, removed, onToggle, titleOf }: {
  step: PlanStep; stage: number; removable: boolean; removed: boolean; onToggle: () => void; titleOf: (key: string) => string;
}) {
  const required = step.depends_on.filter((d) => d.kind !== "advisory");
  const advisory = step.depends_on.filter((d) => d.kind === "advisory");
  return (
    <li className={`rounded-lg border p-4 ${step.safety ? "border-critical/60" : ""} ${removed ? "opacity-50" : ""}`}>
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="neutral">Stage {stage + 1}</Badge>
        <Badge tone={step.safety ? "critical" : step.task_type === "verification" ? "brand" : "info"}>{TASK_TYPE[step.task_type]}</Badge>
        <Badge>{domainLabel(step.department)}</Badge>
        {step.mandatory ? <Badge tone="warning">Required for closure</Badge> : <Badge>Optional</Badge>}
        {step.conditional ? <Badge>Conditional on inspection</Badge> : null}
      </div>
      <p className="mt-2 font-semibold">{step.title}</p>
      <p className="mt-1 text-sm text-muted-foreground">{step.description}</p>
      <dl className="mt-3 grid gap-x-4 gap-y-1 text-xs sm:grid-cols-[auto_1fr]">
        <dt className="font-semibold">Responsible</dt>
        <dd className="text-muted-foreground">{domainLabel(step.department)} department</dd>
        <dt className="font-semibold">Must be completed first</dt>
        <dd className="text-muted-foreground">{required.length ? required.map((d) => titleOf(d.key)).join("; ") : "Nothing. This step can start as soon as the plan is approved."}</dd>
        {advisory.length ? (
          <>
            <dt className="font-semibold">Recommended first</dt>
            <dd className="text-muted-foreground">{advisory.map((d) => titleOf(d.key)).join("; ")} (advisory, does not block)</dd>
          </>
        ) : null}
        <dt className="font-semibold">Evidence required</dt>
        <dd className="text-muted-foreground">
          {step.requires_before || step.requires_after
            ? `Live photos ${[step.requires_before && "before", step.requires_after && "after"].filter(Boolean).join(" and ")} the work, with GPS where possible.`
            : "Work notes; photos are optional."}
        </dd>
        <dt className="font-semibold">Verified by</dt>
        <dd className="text-muted-foreground">{verifierText(step.department)}</dd>
      </dl>
      {step.source_refs.length ? (
        <ul className="mt-2 space-y-1 text-xs">
          {step.source_refs.map((r) => (
            <li key={r.ref} className="text-muted-foreground">
              <span className="font-mono">{r.ref}</span>
              {r.source_id ? ` · ${r.source_id}${r.page_start ? ` p.${r.page_start}${r.page_end && r.page_end !== r.page_start ? `–${r.page_end}` : ""}` : ""}` : ""}
              {r.label ? ` · ${r.label}` : ""}
            </li>
          ))}
        </ul>
      ) : <p className="mt-2 text-xs text-muted-foreground">No curated source reference for this step.</p>}
      {removable ? (
        <Button size="sm" variant="outline" className="mt-3" onClick={onToggle}>{removed ? "Keep step" : "Remove step"}</Button>
      ) : null}
    </li>
  );
}

export function RepairPlanPage() {
  const { reference = "" } = useParams();
  const base = useConsoleBase();
  const [plans, setPlans] = useState<PlanList | null>(null);
  const [graph, setGraph] = useState<RepairGraph | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [removed, setRemoved] = useState<Set<string>>(new Set());
  const [dialog, setDialog] = useState<"approve" | "revise" | "departments" | null>(null);
  const [depts, setDepts] = useState<Set<string>>(new Set());

  const load = useCallback(async () => {
    setError(null);
    try {
      const [p, g] = await Promise.all([tasksService.plans(reference), tasksService.graph(reference)]);
      setPlans(p);
      setGraph(g);
    } catch (caught) {
      setError(workflowErrorMessage(caught));
    }
  }, [reference]);
  useEffect(() => { void load(); }, [load]);

  const latest: RepairPlan | undefined = plans?.items[0];
  const approved = plans?.items.find((p) => p.status === "approved");
  const shown = approved ?? latest;
  const sorted = useMemo(() => shown ? [...shown.steps].sort((a, b) => (shown.stages[a.key] ?? 0) - (shown.stages[b.key] ?? 0)) : [],
    [shown]);

  async function propose() {
    setBusy(true);
    setError(null);
    try {
      await tasksService.propose(reference);
      setRemoved(new Set());
      setNotice("A new proposed plan was generated. Review it before approval.");
      await load();
    } catch (caught) {
      setError(workflowErrorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  if (error && !plans) return <ErrorState message={error} onRetry={load} />;
  if (!plans || !graph) return <LoadingScreen label="Loading repair plan" />;
  const editable = !approved && latest?.status === "proposed" && plans.can_approve;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="font-mono text-sm text-muted-foreground">{reference.toUpperCase()}</p>
          <h1 className="mt-1 text-2xl font-bold">Coordinated repair plan</h1>
          {shown ? (
            <p className="text-sm text-muted-foreground">
              Version {shown.version} · {shown.status} · rules {shown.rules_version}
              {shown.cross_department ? " · cross-department" : ""}
            </p>
          ) : null}
        </div>
        <div className="flex flex-wrap gap-2">
          {plans.can_propose ? <Button variant="outline" onClick={propose} disabled={busy}><Wand2 />{latest ? "Regenerate proposal" : "Propose plan"}</Button> : null}
          {editable && removed.size ? <Button variant="outline" onClick={() => setDialog("revise")}>Save adjusted version</Button> : null}
          {editable && latest ? (
            <Button variant="outline" onClick={() => { setDepts(new Set(latest.departments)); setDialog("departments"); }}>
              Correct departments
            </Button>
          ) : null}
          {editable && !removed.size ? <Button onClick={() => setDialog("approve")}><CheckCircle2 />Approve plan</Button> : null}
          {approved ? <Button asChild variant="outline"><Link to={`${base}/incidents/${reference}/closure`}>Resolution and closure</Link></Button> : null}
        </div>
      </div>

      <IncidentTabs reference={reference.toUpperCase()} current="repair" />

      <InlineAlert tone="info">
        {shown?.note ?? "No plan yet. A proposal is built from templates, the incident's complaints and curated graph relationships. It authorizes nothing until a supervisor approves it."}
      </InlineAlert>
      {notice ? <InlineAlert tone="success">{notice}</InlineAlert> : null}
      {error ? <InlineAlert>{error}</InlineAlert> : null}

      {approved && graph.tasks.length ? (
        <Card>
          <CardHeader>
            <CardTitle>Task dependency graph</CardTitle>
            <CardDescription>Approved {approved.approved_at ? new Date(approved.approved_at).toLocaleString() : ""}: {approved.approval_reason}</CardDescription>
          </CardHeader>
          <CardContent>
            <Suspense fallback={<LoadingScreen label="Loading graph" />}><RepairGraphView graph={graph} base={base} /></Suspense>
          </CardContent>
        </Card>
      ) : null}

      {!shown ? (
        <EmptyState title="No repair plan proposed">
          {plans.can_propose ? "Generate a proposal to start coordinated planning." : "Staff of an involved department can generate a proposal."}
        </EmptyState>
      ) : (
        <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <Card>
            <CardHeader>
              <CardTitle>Steps</CardTitle>
              <CardDescription>
                What needs to be done, in order. Inspections come first and repairs depend on what inspection finds. Safety work never
                waits on routine repair. Each step names the department responsible, what must be completed first, the evidence
                required and who verifies it.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <ol className="space-y-3">
                {sorted.map((s) => (
                  <StepCard key={s.key} step={s} stage={shown.stages[s.key] ?? 0} removed={removed.has(s.key)}
                    titleOf={(key) => shown.steps.find((x) => x.key === key)?.title ?? key}
                    removable={Boolean(editable) && !s.safety && s.task_type !== "verification"}
                    onToggle={() => setRemoved((prev) => {
                      const next = new Set(prev);
                      if (next.has(s.key)) next.delete(s.key); else next.add(s.key);
                      return next;
                    })} />
                ))}
              </ol>
            </CardContent>
          </Card>
          <Card className="h-fit">
            <CardHeader><CardTitle>Basis for this proposal</CardTitle></CardHeader>
            <CardContent className="space-y-4 text-sm">
              <div>
                <p className="font-semibold">Observed reports</p>
                <ul className="mt-1 space-y-1 text-muted-foreground">
                  {(shown.basis.observed ?? []).map((o) => <li key={o.complaint_reference} className="font-mono text-xs">{o.complaint_reference} · {domainLabel(o.domain)}</li>)}
                </ul>
              </div>
              <div>
                <p className="font-semibold">Possible underlying causes (unverified)</p>
                {shown.basis.intelligence?.hypotheses?.length ? (
                  <ul className="mt-1 space-y-1 text-muted-foreground">
                    {shown.basis.intelligence.hypotheses.map((h) => <li key={h.title}>{h.title} · {h.evidence_strength ?? "unrated"} evidence</li>)}
                  </ul>
                ) : <p className="text-muted-foreground">No completed incident analysis was available.</p>}
              </div>
              {shown.basis.safety_step_reason ? (
                <p className="flex gap-2 text-critical"><ShieldAlert className="size-4 shrink-0" aria-hidden="true" />Safety step added: {shown.basis.safety_step_reason}.</p>
              ) : null}
              {plans.items.length > 1 ? (
                <div>
                  <p className="font-semibold">Version history</p>
                  <ul className="mt-1 space-y-1 text-muted-foreground">
                    {plans.items.map((p) => <li key={p.version}>v{p.version} · {p.status}{p.change_reason ? ` · ${p.change_reason}` : ""}</li>)}
                  </ul>
                </div>
              ) : null}
            </CardContent>
          </Card>
        </div>
      )}

      {latest ? (
        <>
          <ReasonDialog open={dialog === "approve"} onOpenChange={(o) => setDialog(o ? "approve" : null)}
            title={`Approve plan version ${latest.version}`} submitLabel="Approve and create tasks"
            description="Approval creates department tasks and authorizes the listed inspections and conditional repairs. Possible causes remain unverified."
            onSubmit={async (reason) => {
              await tasksService.approve(reference, latest.version, reason);
              setNotice("Plan approved. Department tasks were created.");
              await load();
            }} />
          <ReasonDialog open={dialog === "departments"} onOpenChange={(o) => setDialog(o ? "departments" : null)}
            title="Correct departments involved" submitLabel="Regenerate proposal" extraValid={depts.size > 0}
            description="AI classification is advisory. Choose the departments that field evidence shows are involved; the proposal is rebuilt from the same templates and the change is audited."
            onSubmit={async (reason) => {
              await tasksService.propose(reference, { departments: [...depts].sort(), reason });
              setRemoved(new Set());
              setNotice("Proposal regenerated for the corrected departments. Review it before approval.");
              await load();
            }}>
            <fieldset className="space-y-1">
              <legend className="text-sm font-medium">Departments</legend>
              {DOMAINS.map((d) => (
                <label key={d.code} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={depts.has(d.code)} onChange={() => setDepts((prev) => {
                    const next = new Set(prev);
                    if (next.has(d.code)) next.delete(d.code); else next.add(d.code);
                    return next;
                  })} />
                  {d.name}
                </label>
              ))}
            </fieldset>
          </ReasonDialog>
          <ReasonDialog open={dialog === "revise"} onOpenChange={(o) => setDialog(o ? "revise" : null)}
            title="Save adjusted plan" submitLabel="Save as new version"
            description={`Removes ${removed.size} step(s) and their dependency links. The current version is superseded.`}
            onSubmit={async (reason) => {
              await tasksService.revise(reference, latest.version, withoutSteps(latest.steps, removed), reason);
              setRemoved(new Set());
              setNotice("Adjusted version saved. Review and approve it.");
              await load();
            }} />
        </>
      ) : null}
    </div>
  );
}
