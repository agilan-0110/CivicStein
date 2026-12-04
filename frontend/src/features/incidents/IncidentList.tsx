import { Network } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { EmptyState, ErrorState, LoadingScreen } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { DOMAINS } from "@/features/domains";
import { formatTime } from "@/features/complaints/labels";
import { incidentsService, type IncidentFilters } from "@/services/incidentsService";
import type { IncidentStatusFilter, IncidentSummary, Paged } from "@/types";
import { errorMessage } from "@/utils/messages";

import { BandBadge } from "./intelligence/IntelligenceStates";
import { domainLabel, GroupingNote, Pagination, useConsoleBase } from "./shared";

const PAGE_SIZE = 20;

/** Screen 15: incident list with status and domain filters, scoped by the server. */
export function IncidentList() {
  const base = useConsoleBase();
  const [params] = useSearchParams();
  const [filters, setFilters] = useState<Required<Pick<IncidentFilters, "status" | "page" | "sort">> & { domain: string }>({
    status: "open", domain: "", page: 1, sort: params.get("sort") === "priority" ? "priority" : "updated",
  });
  const [data, setData] = useState<Paged<IncidentSummary> | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    setData(null);
    try {
      setData(await incidentsService.list({ ...filters, domain: filters.domain || undefined, page_size: PAGE_SIZE }));
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }, [filters]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-3xl font-bold">Incidents</h1>
        <Button asChild variant="outline"><Link to={`${base}/correlations`}>Correlation proposals</Link></Button>
      </div>

      <form className="grid gap-3 sm:grid-cols-3 lg:max-w-3xl" onSubmit={(e) => e.preventDefault()} aria-label="Filter incidents">
        <Select aria-label="Status" value={filters.status}
          onChange={(e) => setFilters({ ...filters, status: e.target.value as IncidentStatusFilter, page: 1 })}>
          <option value="open">Open</option>
          <option value="merged">Merged</option>
          <option value="all">All statuses</option>
        </Select>
        <Select aria-label="Department" value={filters.domain} onChange={(e) => setFilters({ ...filters, domain: e.target.value, page: 1 })}>
          <option value="">All departments</option>
          {DOMAINS.map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
        </Select>
        <Select aria-label="Sort" value={filters.sort}
          onChange={(e) => setFilters({ ...filters, sort: e.target.value as "updated" | "priority", page: 1 })}>
          <option value="updated">Recently updated</option>
          <option value="priority">Heuristic priority</option>
        </Select>
      </form>

      {error ? <ErrorState message={error} onRetry={load} /> : !data ? <LoadingScreen label="Loading incidents" /> : data.items.length === 0 ? (
        <EmptyState icon={Network} title="No incidents match">
          No incidents in your scope match these filters. Incidents appear when complaints are grouped automatically or by staff approval.
        </EmptyState>
      ) : (
        <div className="overflow-x-auto rounded-lg border">
          <table className="w-full min-w-[760px] text-left text-sm">
            <caption className="sr-only">Incidents</caption>
            <thead className="bg-muted/60 text-xs uppercase tracking-wider text-muted-foreground">
              <tr>{["Incident", "Priority", "Domains", "Complaints", "Status", "Grouped by", "Updated"].map((h) => <th key={h} scope="col" className="px-4 py-3 font-semibold">{h}</th>)}</tr>
            </thead>
            <tbody>
              {data.items.map((incident) => (
                <tr key={incident.reference} className="border-t">
                  <td className="px-4 py-3">
                    <Link to={`${base}/incidents/${encodeURIComponent(incident.reference)}`} className="font-mono font-semibold text-primary underline-offset-4 hover:underline focus-visible:underline">
                      {incident.reference}
                    </Link>
                    <p className="text-xs text-muted-foreground">{incident.title}</p>
                  </td>
                  <td className="px-4 py-3"><BandBadge band={incident.priority_band} score={incident.priority_score} /></td>
                  <td className="px-4 py-3">
                    <div className="flex flex-wrap gap-1">{incident.domains.map((d) => <Badge key={d}>{domainLabel(d)}</Badge>)}</div>
                  </td>
                  <td className="px-4 py-3">{incident.active_complaints}</td>
                  <td className="px-4 py-3">
                    {incident.status === "open" ? <Badge tone="info">Open</Badge> : (
                      <span className="text-xs"><Badge>Merged</Badge>{incident.merged_into_reference ? ` into ${incident.merged_into_reference}` : ""}</span>
                    )}
                  </td>
                  <td className="px-4 py-3 capitalize">{incident.created_by_type}</td>
                  <td className="px-4 py-3 text-muted-foreground">{formatTime(incident.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data ? <Pagination page={filters.page} pageSize={PAGE_SIZE} total={data.total} noun="incident" onPage={(page) => setFilters({ ...filters, page })} /> : null}
      <GroupingNote />
    </div>
  );
}
