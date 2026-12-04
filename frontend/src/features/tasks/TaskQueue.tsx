import { AlarmClock, ClipboardList } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { EmptyState, ErrorState, LoadingScreen } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { domainLabel, Pagination, useConsoleBase, workflowErrorMessage } from "@/features/incidents/shared";
import { tasksService, type TaskFilters } from "@/services/tasksService";
import type { TaskList, TaskStatus } from "@/types/tasks";

import { BAND_TONE, TASK_STATUS, TASK_TYPE } from "./labels";

const FILTERS: { value: TaskStatus | "open"; label: string }[] = [
  { value: "open", label: "All open" }, { value: "pending", label: "Pending" }, { value: "blocked", label: "Blocked" },
  { value: "in_progress", label: "In progress" }, { value: "awaiting_verification", label: "Awaiting verification" },
  { value: "completed", label: "Completed" }, { value: "cancelled", label: "Cancelled" },
];

export function TaskQueue() {
  const base = useConsoleBase();
  const [filters, setFilters] = useState<TaskFilters>({ status: "open", page: 1 });
  const [data, setData] = useState<TaskList | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setData(await tasksService.list(filters));
    } catch (caught) {
      setError(workflowErrorMessage(caught));
    }
  }, [filters]);
  useEffect(() => { void load(); }, [load]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Department task queue</h1>
        <p className="text-sm text-muted-foreground">Tasks exist only after a supervisor approves a repair plan. {data ? `Scope: ${data.scope}.` : ""}</p>
      </div>
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-end gap-4">
          <div className="space-y-1">
            <Label htmlFor="task-status">Status</Label>
            <select id="task-status" value={filters.status} className="h-9 rounded-md border border-input bg-card px-2 text-sm"
              onChange={(e) => setFilters({ ...filters, status: e.target.value as TaskStatus | "open", page: 1 })}>
              {FILTERS.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
            </select>
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={Boolean(filters.mine)} onChange={(e) => setFilters({ ...filters, mine: e.target.checked, page: 1 })} />
            Assigned to me
          </label>
          <Button size="sm" variant="outline" onClick={load}>Refresh</Button>
        </CardHeader>
        <CardContent>
          {error ? <ErrorState message={error} onRetry={load} /> : !data ? <LoadingScreen label="Loading tasks" /> : data.items.length === 0 ? (
            <EmptyState icon={ClipboardList} title="No tasks match">Approved repair plans create tasks for your department.</EmptyState>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs uppercase text-muted-foreground">
                  <tr><th className="p-2">Task</th><th className="p-2">Department</th><th className="p-2">Type</th><th className="p-2">Priority</th>
                    <th className="p-2">Status</th><th className="p-2">Demo SLA</th><th className="p-2">Incident</th></tr>
                </thead>
                <tbody>
                  {data.items.map((t) => (
                    <tr key={t.reference} className="border-t">
                      <td className="p-2">
                        <Link to={`${base}/tasks/${t.reference}`} className="font-mono text-xs text-primary hover:underline">{t.reference}</Link>
                        <p className="font-medium">{t.title}</p>
                        <p className="text-xs text-muted-foreground">{t.assignee_name ? `Assigned: ${t.assignee_name}` : "Unassigned"}</p>
                      </td>
                      <td className="p-2">{domainLabel(t.department)}</td>
                      <td className="p-2">
                        <Badge tone={t.safety ? "critical" : "neutral"}>{TASK_TYPE[t.task_type]}</Badge>
                        {t.mandatory ? <span className="ml-1 text-xs text-muted-foreground">required for closure</span> : null}
                      </td>
                      <td className="p-2"><Badge tone={BAND_TONE[t.priority_band]}>{t.priority_band}</Badge></td>
                      <td className="p-2"><Badge tone={TASK_STATUS[t.status].tone}>{TASK_STATUS[t.status].label}</Badge></td>
                      <td className="p-2 text-xs">
                        {t.sla ? (
                          <span className={t.sla.resolution_overdue || t.sla.response_overdue ? "text-critical" : "text-muted-foreground"}>
                            <AlarmClock className="mr-1 inline size-3" aria-hidden="true" />
                            {t.sla.response_overdue && t.status !== "completed" ? "Response overdue" : t.sla.resolution_overdue ? "Resolution overdue"
                              : `Due ${new Date(t.sla.resolution_due_at).toLocaleString()}`}
                          </span>
                        ) : "—"}
                      </td>
                      <td className="p-2"><Link to={`${base}/incidents/${t.incident_reference}`} className="font-mono text-xs hover:underline">{t.incident_reference}</Link></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-3 text-xs text-muted-foreground">SLA targets are demonstration values, not official municipal commitments.</p>
              <Pagination page={data.page} pageSize={data.page_size} total={data.total} noun="task" onPage={(page) => setFilters({ ...filters, page })} />
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
