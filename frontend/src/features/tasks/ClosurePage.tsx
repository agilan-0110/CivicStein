import { CheckCircle2, Megaphone, XCircle } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { ErrorState, InlineAlert, LoadingScreen } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { IncidentTabs } from "@/features/incidents/IncidentTabs";
import { ReasonDialog, useConsoleBase, workflowErrorMessage } from "@/features/incidents/shared";
import { tasksService } from "@/services/tasksService";
import type { ClosureCheck } from "@/types/tasks";

const GATE_LABELS: Record<string, string> = {
  incident_open: "Incident is open",
  approved_plan: "Repair plan approved",
  all_tasks_finished: "All tasks finished",
  mandatory_tasks_satisfied: "Required tasks done",
  required_evidence: "Required repair evidence",
  verification: "Supervisor verification recorded",
};

export function ClosurePage() {
  const { reference = "" } = useParams();
  const base = useConsoleBase();
  const [check, setCheck] = useState<ClosureCheck | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [dialog, setDialog] = useState<"close" | "notice" | null>(null);
  const [publicText, setPublicText] = useState("");

  const load = useCallback(async () => {
    setError(null);
    try {
      setCheck(await tasksService.closureCheck(reference));
    } catch (caught) {
      setError(workflowErrorMessage(caught));
    }
  }, [reference]);
  useEffect(() => { void load(); }, [load]);

  if (error && !check) return <ErrorState message={error} onRetry={load} />;
  if (!check) return <LoadingScreen label="Checking closure requirements" />;
  const closed = check.status === "closed";

  return (
    <div className="space-y-6">
      <div>
        <p className="font-mono text-sm text-muted-foreground">{check.incident_reference} · {check.status}</p>
        <h1 className="mt-1 text-2xl font-bold">Resolution verification and closure</h1>
      </div>
      <IncidentTabs reference={check.incident_reference} current="closure" />
      {notice ? <InlineAlert tone="success">{notice}</InlineAlert> : null}
      {error ? <InlineAlert>{error}</InlineAlert> : null}
      <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card>
          <CardHeader>
            <CardTitle>Closure gates</CardTitle>
            <CardDescription>
              Checked on the server. Every check must pass: an approved plan, every required task finished and verified by a
              supervisor, and the required repair evidence. Then a supervisor of an involved department or an administrator can close the incident.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="space-y-3">
              {check.gates.map((g) => (
                <li key={g.code} className="flex gap-3 rounded-lg border p-3">
                  {g.passed ? <CheckCircle2 className="size-5 shrink-0 text-success" aria-label="passed" />
                    : <XCircle className="size-5 shrink-0 text-critical" aria-label="failed" />}
                  <div className="text-sm">
                    <p className="font-semibold">{GATE_LABELS[g.code] ?? g.code}</p>
                    <p className="text-muted-foreground">{g.message}</p>
                    {g.tasks.length ? (
                      <p className="mt-1 flex flex-wrap gap-1">
                        {g.tasks.map((t) => {
                          const ref = t.split(":")[0];
                          return <Link key={t} to={`${base}/tasks/${ref}`} className="font-mono text-xs hover:underline">{t}</Link>;
                        })}
                      </p>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
            {check.cancelled_mandatory.length ? (
              <InlineAlert tone="info" className="mt-4">
                Required tasks cancelled as not needed (recorded in the closure decision): {check.cancelled_mandatory.join(", ")}
              </InlineAlert>
            ) : null}
            <div className="mt-4 flex flex-wrap items-center gap-3">
              {closed ? <Badge tone="success">Incident closed</Badge> : (
                <Button disabled={!check.can_close || !check.can_approve_closure} onClick={() => setDialog("close")}>
                  Approve resolution and close
                </Button>
              )}
              {!closed && !check.can_approve_closure ? (
                <span className="text-sm text-muted-foreground">Closure needs a supervisor of an involved department or an administrator.</span>
              ) : null}
            </div>
          </CardContent>
        </Card>
        <Card className="h-fit">
          <CardHeader>
            <CardTitle className="flex items-center gap-2"><Megaphone className="size-4" aria-hidden="true" />Public safety notice</CardTitle>
            <CardDescription>Shown on the public map with fixed advice to keep away and contact emergency or utility services.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            <Label htmlFor="public-notice">Notice text (max 280 characters, leave empty to clear)</Label>
            <textarea id="public-notice" rows={3} maxLength={280} value={publicText} onChange={(e) => setPublicText(e.target.value)}
              className="w-full rounded-md border border-input bg-card px-3 py-2 text-sm" />
            <Button size="sm" variant="outline" disabled={!check.can_approve_closure} onClick={() => setDialog("notice")}>Publish notice</Button>
          </CardContent>
        </Card>
      </div>
      <ReasonDialog open={dialog === "close"} onOpenChange={(o) => setDialog(o ? "close" : null)} title="Close incident"
        description="Linked citizen reports will show as resolved. Complaint references and guest tracking stay unchanged."
        submitLabel="Close incident" onSubmit={async (reason) => {
          const result = await tasksService.close(reference, reason);
          setNotice(`Incident closed. ${result.complaints_updated} linked report(s) updated.`);
          await load();
        }} />
      <ReasonDialog open={dialog === "notice"} onOpenChange={(o) => setDialog(o ? "notice" : null)} title="Publish public notice"
        submitLabel="Publish" onSubmit={async (reason) => {
          await tasksService.publicNotice(reference, publicText, reason);
          setNotice(publicText.trim() ? "Public notice published." : "Public notice cleared.");
        }} />
    </div>
  );
}
