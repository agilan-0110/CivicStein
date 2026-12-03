import { FileText, Plus } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { EmptyState, ErrorState, LoadingScreen } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ComplaintTracker, useComplaint } from "@/features/complaints/ComplaintTracker";
import { DOMAIN_LABELS, formatTime, STATUS_LABELS } from "@/features/complaints/labels";
import { complaintsService } from "@/services/complaintsService";
import type { ComplaintSummary } from "@/types";
import { errorMessage } from "@/utils/messages";

export function ReportList({ items }: { items: ComplaintSummary[] }) {
  return (
    <ul className="space-y-3">
      {items.map((item) => (
        <li key={item.reference}>
          <Link to={`/citizen/reports/${item.reference}`} className="block space-y-2 rounded-lg border bg-card p-4 hover:border-primary">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-heading font-semibold">{item.reference}</span>
              <Badge tone={item.status === "awaiting_review" ? "info" : "neutral"}>{STATUS_LABELS[item.status] ?? item.status}</Badge>
            </div>
            <p className="line-clamp-2 text-sm text-muted-foreground">{item.description || "(voice description)"}</p>
            <p className="text-xs text-muted-foreground">{formatTime(item.received_at)}
              {item.preliminary_categories[0] ? ` · Suggested: ${DOMAIN_LABELS[item.preliminary_categories[0].domain]} (advisory)` : ""}</p>
          </Link>
        </li>
      ))}
    </ul>
  );
}

/** Screen 12: the signed-in citizen's own reports. */
export function MyReports() {
  const [page, setPage] = useState(1);
  const [data, setData] = useState<{ items: ComplaintSummary[]; total: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    setError(null);
    try {
      setData(await complaintsService.mine(page, 20));
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }, [page]);
  useEffect(() => {
    void load();
  }, [load]);

  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!data) return <LoadingScreen label="Loading your reports" />;
  const pages = Math.max(1, Math.ceil(data.total / 20));
  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-3xl font-bold">My reports</h1>
        <Button asChild size="sm"><Link to="/report"><Plus />New report</Link></Button>
      </div>
      {data.items.length === 0 ? (
        <EmptyState icon={FileText} title="No reports yet" action={<Button asChild><Link to="/report">Report an issue</Link></Button>}>Reports you submit appear here with their progress.</EmptyState>
      ) : <ReportList items={data.items} />}
      {data.total > 20 ? (
        <div className="flex justify-between text-sm">
          <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
          <span>Page {page} of {pages}</span>
          <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</Button>
        </div>
      ) : null}
    </div>
  );
}

export function CitizenReportDetail() {
  const { reference } = useParams();
  const { complaint, error } = useComplaint(reference ?? null);
  if (error) return <ErrorState message={error} />;
  if (!complaint) return <LoadingScreen label="Loading report" />;
  return <ComplaintTracker complaint={complaint} />;
}
