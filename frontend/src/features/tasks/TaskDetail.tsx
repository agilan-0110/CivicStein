import { ArrowLeft, Camera, Lock, MapPin, Upload } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { LiveCamera } from "@/components/media/LiveCamera";
import { ErrorState, InlineAlert, LoadingScreen } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { domainLabel, ReasonDialog, useConsoleBase, workflowErrorMessage } from "@/features/incidents/shared";
import { tasksService } from "@/services/tasksService";
import type { Assignee, TaskAction, TaskDetail as Detail } from "@/types/tasks";

import { BAND_TONE, TASK_STATUS, TASK_TYPE, verifierText } from "./labels";

type Dialog = "verify" | "reject" | "cancel" | "exception" | "submit" | null;
type Fix = { latitude: number; longitude: number; accuracy: number };

function EvidenceCapture({ task, onSaved }: { task: Detail; onSaved: (d: Detail) => void }) {
  const [phase, setPhase] = useState<"before" | "during" | "after">(task.requires_before && !task.evidence.some((e) => e.phase === "before") ? "before" : "after");
  const [photo, setPhoto] = useState<Blob | null>(null);
  const [capturedAt, setCapturedAt] = useState<string | null>(null);
  const [fix, setFix] = useState<Fix | null>(null);
  const [gpsError, setGpsError] = useState<string | null>(null);
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function locate() {
    setGpsError(null);
    if (!navigator.geolocation) return setGpsError("Location is not available on this device.");
    navigator.geolocation.getCurrentPosition(
      (p) => setFix({ latitude: p.coords.latitude, longitude: p.coords.longitude, accuracy: p.coords.accuracy }),
      () => setGpsError("Location permission was denied or timed out. You can upload without GPS."),
      { enableHighAccuracy: true, timeout: 15000 });
  }

  async function upload() {
    if (!photo) return;
    setBusy(true);
    setError(null);
    try {
      onSaved(await tasksService.addEvidence(task.reference, {
        phase, photo, capturedAt, notes, latitude: fix?.latitude, longitude: fix?.longitude, accuracy: fix?.accuracy,
      }));
      setPhoto(null);
      setNotes("");
    } catch (caught) {
      setError(workflowErrorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-3">
        <div className="space-y-1">
          <Label htmlFor="ev-phase">Phase</Label>
          <select id="ev-phase" value={phase} onChange={(e) => setPhase(e.target.value as typeof phase)}
            className="h-9 rounded-md border border-input bg-card px-2 text-sm">
            <option value="before">Before repair</option><option value="during">During repair</option><option value="after">After repair</option>
          </select>
        </div>
        <Button type="button" size="sm" variant="outline" onClick={locate}><MapPin />{fix ? `GPS ±${Math.round(fix.accuracy)} m` : "Add live GPS"}</Button>
      </div>
      {gpsError ? <p className="text-xs text-muted-foreground">{gpsError}</p> : null}
      <LiveCamera photo={photo} onCapture={(blob, at) => { setPhoto(blob); setCapturedAt(at); }} onClear={() => setPhoto(null)} />
      <div className="space-y-1">
        <Label htmlFor="ev-notes">Repair notes (optional)</Label>
        <textarea id="ev-notes" rows={2} maxLength={1000} value={notes} onChange={(e) => setNotes(e.target.value)}
          className="w-full rounded-md border border-input bg-card px-3 py-2 text-sm" />
      </div>
      {error ? <InlineAlert>{error}</InlineAlert> : null}
      <Button onClick={upload} disabled={!photo || busy}><Upload />Upload {phase} photo</Button>
      <p className="text-xs text-muted-foreground">Capture from a safe position. Never approach live electrical hazards or open excavations to take a photo.</p>
    </div>
  );
}

export function TaskDetail() {
  const { reference = "" } = useParams();
  const base = useConsoleBase();
  const [task, setTask] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [cancelKind, setCancelKind] = useState<"not_required" | "invalid">("not_required");
  const [assignees, setAssignees] = useState<Assignee[]>([]);
  const [assignee, setAssignee] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      setTask(await tasksService.detail(reference));
    } catch (caught) {
      setError(workflowErrorMessage(caught));
    }
  }, [reference]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (task?.permissions.allowed_actions.includes("assign")) {
      tasksService.assignees(task.department).then(setAssignees).catch(() => setAssignees([]));
    }
  }, [task?.department, task?.permissions.allowed_actions]);

  async function run(fn: () => Promise<Detail>) {
    setBusy(true);
    setActionError(null);
    try {
      setTask(await fn());
    } catch (caught) {
      setActionError(workflowErrorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  async function view(evidenceId: string) {
    try {
      const { url } = await tasksService.evidenceUrl(reference, evidenceId);
      window.open(url, "_blank", "noopener,noreferrer");
    } catch (caught) {
      setActionError(workflowErrorMessage(caught));
    }
  }

  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!task) return <LoadingScreen label="Loading task" />;
  const can = (a: TaskAction) => task.permissions.allowed_actions.includes(a);
  const status = TASK_STATUS[task.status];
  const missing = [task.requires_before && !task.evidence.some((e) => e.phase === "before") && "before",
    task.requires_after && !task.evidence.some((e) => e.phase === "after") && "after"].filter(Boolean) as string[];
  const needed = [task.requires_before && "before", task.requires_after && "after"].filter(Boolean) as string[];
  const pending = task.prerequisites.filter((p) => !p.satisfied && p.kind !== "advisory");

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link to={`${base}/incidents/${task.incident_reference}/repair`} className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
            <ArrowLeft className="size-4" aria-hidden="true" />{task.incident_reference} repair plan
          </Link>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Badge tone={status.tone}>{status.label}</Badge>
            <Badge tone={task.safety ? "critical" : "neutral"}>{TASK_TYPE[task.task_type]}</Badge>
            <Badge tone={BAND_TONE[task.priority_band]}>{task.priority_band}</Badge>
            {task.mandatory ? <Badge tone="warning">Required for closure</Badge> : null}
            {task.conditional ? <Badge>Conditional on inspection</Badge> : null}
          </div>
          <h1 className="mt-2 font-mono text-2xl font-bold">{task.reference}</h1>
          <p className="text-lg">{task.title}</p>
          <p className="text-sm text-muted-foreground">{task.department_name} · {task.assignee_name ? `Assigned to ${task.assignee_name}` : "Unassigned"}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {can("acknowledge") ? <Button disabled={busy} onClick={() => run(() => tasksService.acknowledge(reference))}>Acknowledge</Button> : null}
          {can("start") ? <Button disabled={busy} onClick={() => run(() => tasksService.start(reference))}>Start work</Button> : null}
          {can("submit") ? <Button disabled={busy} onClick={() => setDialog("submit")}>Submit for verification</Button> : null}
          {can("verify") ? <Button onClick={() => setDialog("verify")}>Verify</Button> : null}
          {can("reject") ? <Button variant="outline" onClick={() => setDialog("reject")}>Return for rework</Button> : null}
          {can("cancel") ? <Button variant="outline" onClick={() => setDialog("cancel")}>Cancel task</Button> : null}
        </div>
      </div>

      {task.blocked_by.length ? (
        <InlineAlert tone="info">
          <Lock className="mr-1 inline size-4" aria-hidden="true" />Blocked until: {task.blocked_by.join("; ")}
          <span className="mt-1 block text-xs">A task waits until every step it depends on is completed, or cancelled as not required. Safety interventions never wait for routine work.</span>
        </InlineAlert>
      ) : null}
      {actionError ? <InlineAlert>{actionError}</InlineAlert> : null}
      {task.status_reason ? <InlineAlert tone="info">Last decision: {task.status_reason}</InlineAlert> : null}

      <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div className="min-w-0 space-y-6">
          <Card>
            <CardHeader><CardTitle>At a glance</CardTitle></CardHeader>
            <CardContent>
              <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-[auto_1fr]">
                <dt className="font-semibold">What needs to be done</dt>
                <dd>{task.title}</dd>
                <dt className="font-semibold">Responsible</dt>
                <dd>{task.department_name}{task.assignee_name ? ` · assigned to ${task.assignee_name}` : " · not assigned yet (a department supervisor assigns it)"}</dd>
                <dt className="font-semibold">Can it start?</dt>
                <dd>{pending.length ? `Not yet: ${pending.length} step${pending.length === 1 ? "" : "s"} must be completed first.` : task.blocked_by.length ? "Not yet: see the blocking reason above." : "Yes. Nothing blocks it."}</dd>
                <dt className="font-semibold">Must be completed first</dt>
                <dd>{pending.length ? pending.map((p) => `${p.title} (${p.reference})`).join("; ") : "Nothing outstanding."}</dd>
                <dt className="font-semibold">Evidence required</dt>
                <dd>{needed.length ? `Live photos ${needed.join(" and ")} the work${missing.length && !task.evidence_exception_reason ? `; still missing: ${missing.join(" and ")}` : "; provided or excepted"}.` : "Work notes when submitting; photos are optional."}</dd>
                <dt className="font-semibold">Verified by</dt>
                <dd>{verifierText(task.department)}</dd>
              </dl>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>Work description</CardTitle></CardHeader>
            <CardContent className="space-y-3 text-sm">
              <p>{task.description}</p>
              {task.work_notes ? <p><span className="font-semibold">Submitted notes:</span> {task.work_notes}</p> : null}
              {task.source_refs.length ? (
                <ul className="space-y-1 text-xs text-muted-foreground">
                  {task.source_refs.map((r) => (
                    <li key={r.ref}><span className="font-mono">{r.ref}</span>{r.source_id ? ` · ${r.source_id}${r.page_start ? ` p.${r.page_start}` : ""}` : ""}{r.label ? ` · ${r.label}` : ""}</li>
                  ))}
                </ul>
              ) : null}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2"><Camera className="size-4" aria-hidden="true" />Field repair evidence</CardTitle>
              <CardDescription>{task.evidence_note}</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              {missing.length && !task.evidence_exception_reason ? (
                <InlineAlert tone="info">Required before submission: {missing.join(" and ")} photo.</InlineAlert>
              ) : null}
              {task.evidence_exception_reason ? <InlineAlert tone="info">Evidence exception approved: {task.evidence_exception_reason}</InlineAlert> : null}
              {task.evidence.length ? (
                <ul className="divide-y text-sm">
                  {task.evidence.map((e) => (
                    <li key={e.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                      <span>
                        <Badge>{e.phase}</Badge>{" "}
                        {e.from_complaint ? "Citizen report photo" : new Date(e.captured_at ?? e.created_at).toLocaleString()}
                        {e.latitude !== null ? ` · GPS ${e.latitude.toFixed(5)}, ${e.longitude?.toFixed(5)} ±${Math.round(e.gps_accuracy_m ?? 0)} m` : " · no GPS"}
                        {e.possible_duplicate ? " · possible duplicate image" : ""}
                        {e.notes ? <span className="block text-xs text-muted-foreground">{e.notes}</span> : null}
                      </span>
                      <Button size="sm" variant="outline" onClick={() => view(e.id)}>View</Button>
                    </li>
                  ))}
                </ul>
              ) : <p className="text-sm text-muted-foreground">No evidence yet.</p>}
              {can("add_evidence") ? <EvidenceCapture task={task} onSaved={setTask} /> : null}
              {can("evidence_exception") && !task.evidence_exception_reason && missing.length ? (
                <Button size="sm" variant="outline" onClick={() => setDialog("exception")}>Approve safety evidence exception</Button>
              ) : null}
            </CardContent>
          </Card>
        </div>
        <div className="min-w-0 space-y-6">
          {can("assign") ? (
            <Card>
              <CardHeader><CardTitle>Assignment</CardTitle></CardHeader>
              <CardContent className="space-y-2">
                <Label htmlFor="assignee">Assign to department staff</Label>
                <select id="assignee" value={assignee} onChange={(e) => setAssignee(e.target.value)}
                  className="h-9 w-full rounded-md border border-input bg-card px-2 text-sm">
                  <option value="">Select a person</option>
                  {assignees.map((a) => <option key={a.id} value={a.id}>{a.name} ({a.role})</option>)}
                </select>
                <Button size="sm" disabled={!assignee || busy} onClick={() => run(() => tasksService.assign(reference, assignee))}>Assign</Button>
              </CardContent>
            </Card>
          ) : null}
          <Card>
            <CardHeader><CardTitle>Dependencies</CardTitle></CardHeader>
            <CardContent className="space-y-3 text-sm">
              <div>
                <p className="font-semibold">Must be completed first</p>
                {task.prerequisites.length ? task.prerequisites.map((p) => (
                  <p key={p.reference}><Link className="font-mono text-xs hover:underline" to={`${base}/tasks/${p.reference}`}>{p.reference}</Link> {p.title}{" "}
                    <Badge tone={p.satisfied ? "success" : "warning"}>{p.satisfied ? "done" : p.kind === "advisory" ? "recommended first" : "not done yet"}</Badge></p>
                )) : <p className="text-muted-foreground">None</p>}
              </div>
              <div>
                <p className="font-semibold">Waiting for this task</p>
                {task.dependents.length ? task.dependents.map((d) => (
                  <p key={d.reference}><Link className="font-mono text-xs hover:underline" to={`${base}/tasks/${d.reference}`}>{d.reference}</Link> {d.title} · {domainLabel(d.department)}</p>
                )) : <p className="text-muted-foreground">None</p>}
              </div>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>Task history</CardTitle></CardHeader>
            <CardContent>
              <ol className="space-y-2 text-sm">
                {task.events.map((e, i) => (
                  <li key={i} className="border-l-2 pl-3">
                    <p className="font-medium">{e.event_type.replace(/_/g, " ")}{e.to_status ? ` → ${TASK_STATUS[e.to_status as keyof typeof TASK_STATUS]?.label ?? e.to_status}` : ""}</p>
                    <p className="text-xs text-muted-foreground">{e.actor_name} · {new Date(e.created_at).toLocaleString()}</p>
                    {e.reason ? <p className="text-xs">{e.reason}</p> : null}
                  </li>
                ))}
              </ol>
              {task.sla ? <p className="mt-3 text-xs text-muted-foreground">{task.sla.note} Response due {new Date(task.sla.response_due_at).toLocaleString()}, resolution due {new Date(task.sla.resolution_due_at).toLocaleString()}.</p> : null}
            </CardContent>
          </Card>
        </div>
      </div>

      <ReasonDialog open={dialog === "verify"} onOpenChange={(o) => setDialog(o ? "verify" : null)} title="Verify completed work"
        description="Confirm you reviewed the evidence and notes. Photos and GPS are not proof of technical completion." submitLabel="Verify task"
        onSubmit={async (reason) => setTask(await tasksService.verify(reference, reason))} />
      <ReasonDialog open={dialog === "reject"} onOpenChange={(o) => setDialog(o ? "reject" : null)} title="Return for rework"
        submitLabel="Return task" destructive onSubmit={async (reason) => setTask(await tasksService.reject(reference, reason))} />
      <ReasonDialog open={dialog === "exception"} onOpenChange={(o) => setDialog(o ? "exception" : null)} title="Safety evidence exception"
        description="Allow submission without the missing photos because capture is unsafe or impossible. Recorded in the audit log."
        submitLabel="Approve exception" onSubmit={async (reason) => setTask(await tasksService.evidenceException(reference, reason))} />
      <ReasonDialog open={dialog === "submit"} onOpenChange={(o) => setDialog(o ? "submit" : null)} title="Submit for verification"
        description="Describe the work done or the inspection finding. A supervisor will verify it." submitLabel="Submit"
        onSubmit={async (note) => setTask(await tasksService.submit(reference, note))} />
      <ReasonDialog open={dialog === "cancel"} onOpenChange={(o) => setDialog(o ? "cancel" : null)} title="Cancel task" destructive
        description="Only 'not required' (for example, inspection found no leak) satisfies dependent tasks and closure. 'Invalid' keeps them blocked."
        submitLabel="Cancel task" onSubmit={async (reason) => setTask(await tasksService.cancel(reference, cancelKind, reason))}>
        <div className="space-y-1">
          <Label htmlFor="cancel-kind">Cancellation type</Label>
          <select id="cancel-kind" value={cancelKind} onChange={(e) => setCancelKind(e.target.value as typeof cancelKind)}
            className="h-9 w-full rounded-md border border-input bg-card px-2 text-sm">
            <option value="not_required">Not required (inspection finding)</option>
            <option value="invalid">Invalid task</option>
          </select>
        </div>
      </ReasonDialog>
    </div>
  );
}
