import { ArrowRight, ClipboardList, Network } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { EmptyState, ErrorState, LoadingScreen } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/features/auth/AuthContext";
import { GroupingNote, useConsoleBase } from "@/features/incidents/shared";
import { incidentsService } from "@/services/incidentsService";
import type { StaffOverview } from "@/types";
import { errorMessage, ROLE_LABELS } from "@/utils/messages";

function scopeText(scope: string, departmentName: string | null | undefined): string {
  if (scope === "all departments") return "All departments";
  return departmentName ?? scope.replace(/^department:/, "");
}

/** Screen 14: every number comes from GET /staff/overview within the caller's scope. */
export function OfficialOverview() {
  const { user } = useAuth();
  const base = useConsoleBase();
  const [data, setData] = useState<StaffOverview | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setData(await incidentsService.overview());
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const tiles = data ? ([
    ["Active incidents", data.active_incidents, "Open master incidents in your scope"],
    ["Complaints in active incidents", data.complaints_in_active_incidents, "Individual reports grouped under open incidents"],
    ["Pending proposals", data.pending_proposals, "Correlation proposals awaiting a staff decision"],
    ["Pending cross-category", data.pending_cross_category, "Proposals that need a supervisor or administrator"],
    ["Auto-grouped", data.auto_grouped, "Same-category pairs grouped under strict thresholds"],
    ["Approved", data.approved, "Proposals approved by staff"],
    ["Rejected", data.rejected, "Proposals rejected by staff"],
  ] as const) : [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold">Command Center</h1>
        <p className="mt-1 text-muted-foreground">
          {user ? ROLE_LABELS[user.role] : ""} · {data ? scopeText(data.scope, user?.department_name) : user?.department_name ?? "No department assigned"}
        </p>
      </div>

      {error ? <ErrorState message={error} onRetry={load} /> : !data ? <LoadingScreen label="Loading incident counts" /> : (
        <>
          <section aria-labelledby="counts-heading" className="space-y-3">
            <h2 id="counts-heading" className="sr-only">Incident and approval counts</h2>
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              {tiles.map(([label, value, hint]) => (
                <Card key={label}>
                  <CardHeader>
                    <CardDescription>{label}</CardDescription>
                    <CardTitle className="font-heading text-3xl" data-testid={`count-${label}`}>{value}</CardTitle>
                    <p className="text-xs text-muted-foreground">{hint}</p>
                  </CardHeader>
                </Card>
              ))}
            </div>
          </section>

          {data.priority_bands && data.intelligence ? (
            <section aria-labelledby="priority-heading" className="space-y-3">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 id="priority-heading" className="text-lg font-semibold">Open incidents by heuristic priority</h2>
                <Link className="text-sm underline" to={`${base}/incidents?sort=priority`}>View by priority</Link>
              </div>
              <div className="grid gap-4 sm:grid-cols-3 xl:grid-cols-5">
                {(["critical", "high", "moderate", "low", "unscored"] as const).map((band) => (
                  <Card key={band}>
                    <CardHeader>
                      <CardDescription className="capitalize">{band}</CardDescription>
                      <CardTitle className="font-heading text-3xl" data-testid={`band-${band}`}>{data.priority_bands?.[band] ?? 0}</CardTitle>
                    </CardHeader>
                  </Card>
                ))}
              </div>
              <p className="text-xs text-muted-foreground">
                Heuristic priority, not an official commitment. Incident analysis states:{" "}
                {([["complete", "complete"], ["stale", "may be out of date"], ["pending", "pending"], ["insufficient_evidence", "more investigation needed"], ["failed", "failed"], ["none", "not analysed"]] as const)
                  .map(([key, label]) => <span key={key} data-testid={`intel-${key}`} className="mr-3">{label} {data.intelligence?.[key] ?? 0}</span>)}
              </p>
            </section>
          ) : null}
          {data.pending_proposals > 0 ? (
            <Card>
              <CardHeader className="flex-row flex-wrap items-center justify-between gap-3">
                <div>
                  <CardTitle>{data.pending_proposals} correlation proposal{data.pending_proposals === 1 ? "" : "s"} awaiting review</CardTitle>
                  <CardDescription>
                    {data.pending_cross_category > 0
                      ? `${data.pending_cross_category} cross-category proposal${data.pending_cross_category === 1 ? "" : "s"} need supervisor or administrator approval.`
                      : "All pending proposals are same-category."}
                  </CardDescription>
                </div>
                <Button asChild><Link to={`${base}/correlations`}>Review proposals<ArrowRight /></Link></Button>
              </CardHeader>
            </Card>
          ) : null}

          {data.active_incidents === 0 && data.pending_proposals === 0 ? (
            <EmptyState icon={Network} title="No incidents yet">
              No complaints in your scope have been grouped or proposed for grouping. Nothing here is simulated.
            </EmptyState>
          ) : (
            <div className="flex flex-wrap gap-3">
              <Button asChild variant="outline"><Link to={`${base}/incidents`}>View incidents</Link></Button>
            </div>
          )}

          <GroupingNote />
        </>
      )}

      <EmptyState icon={ClipboardList} title="No department tasks yet">
        Repair tasks with dependencies arrive in a later release, after incidents are approved.
      </EmptyState>
    </div>
  );
}
