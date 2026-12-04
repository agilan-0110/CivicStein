import { AlertTriangle, ArrowLeft, CheckCircle2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { ErrorState, LoadingScreen } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { domainLabel } from "@/features/incidents/shared";
import { PUBLIC_STATUS } from "@/features/tasks/labels";
import { ApiError } from "@/services/apiClient";
import { publicService } from "@/services/tasksService";
import type { PublicIncidentDetail as Detail } from "@/types/tasks";
import { errorMessage } from "@/utils/messages";

export function PublicIncidentDetail({ backTo = "/map" }: { backTo?: string }) {
  const { reference = "" } = useParams();
  const [data, setData] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setData(await publicService.incident(reference));
    } catch (caught) {
      setError(caught instanceof ApiError && caught.status === 404 ? "This incident is not available on the public map." : errorMessage(caught));
    }
  }, [reference]);
  useEffect(() => { void load(); }, [load]);

  if (error) return <div className="container py-8"><ErrorState message={error} onRetry={load} /></div>;
  if (!data) return <LoadingScreen label="Loading incident" />;
  const status = PUBLIC_STATUS[data.public_status];
  return (
    <div className="container max-w-2xl space-y-4 py-6">
      <Link to={backTo} className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-4" aria-hidden="true" />Back to map
      </Link>
      <div>
        <Badge tone={status.tone}>{status.label}</Badge>
        <h1 className="mt-2 text-2xl font-bold">{domainLabel(data.primary_domain)} incident</h1>
        <p className="font-mono text-sm text-muted-foreground">{data.reference}</p>
        <p className="text-sm text-muted-foreground">
          {data.report_count} citizen report{data.report_count === 1 ? "" : "s"} · {data.domains.map(domainLabel).join(", ")}
        </p>
      </div>
      {data.public_notice ? (
        <div role="alert" className="rounded-lg border border-critical/50 bg-critical/10 p-4 text-sm">
          <p className="flex gap-2 font-semibold"><AlertTriangle className="size-4 shrink-0" aria-hidden="true" />{data.public_notice}</p>
          <p className="mt-1">{data.safety_advice}</p>
        </div>
      ) : null}
      <Card>
        <CardHeader><CardTitle>Progress</CardTitle></CardHeader>
        <CardContent className="space-y-4">
          <ol className="space-y-2">
            {data.milestones.map((m) => (
              <li key={m.code} className="flex gap-2 text-sm">
                <CheckCircle2 className="size-4 shrink-0 text-success" aria-hidden="true" />
                <span>{m.label} <span className="text-muted-foreground">· {new Date(m.at).toLocaleString()}</span></span>
              </li>
            ))}
          </ol>
          {data.progress.length ? (
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase text-muted-foreground">
                <tr><th className="py-1">Department</th><th>Not started</th><th>In progress</th><th>Done</th></tr>
              </thead>
              <tbody>
                {data.progress.map((p) => (
                  <tr key={p.department} className="border-t"><td className="py-1">{p.department}</td><td>{p.not_started}</td><td>{p.in_progress}</td><td>{p.done}</td></tr>
                ))}
              </tbody>
            </table>
          ) : <p className="text-sm text-muted-foreground">No repair work has been planned yet.</p>}
        </CardContent>
      </Card>
      <p className="text-xs text-muted-foreground">{data.disclaimer}</p>
    </div>
  );
}
