import { GitMerge, History, RefreshCw, Scissors, Users, Wrench } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { EmptyState, ErrorState, InlineAlert, LoadingScreen } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/features/auth/AuthContext";
import { AI_LABELS, formatTime, STATUS_LABELS } from "@/features/complaints/labels";
import { incidentsService } from "@/services/incidentsService";
import type { Candidate, HistoryEntry, IncidentDetail as Detail, IncidentMember } from "@/types";

import { IntelligenceSummaryPanel } from "./intelligence/IntelligenceSummary";
import {
  CANDIDATE_STATUS, canManageIncidents, domainLabel, formatDistance, formatPercent, GroupingNote, ReasonDialog, useConsoleBase, workflowErrorMessage,
} from "./shared";

const EVENT_LABELS: Record<string, string> = {
  created: "Incident created",
  auto_grouped: "Automatically grouped",
  approved: "Proposal approved",
  rejected: "Proposal rejected",
  merged: "Incidents merged",
  split: "Complaints split",
  "incident.auto_grouped": "Automatic grouping recorded",
  "incident.candidate_approved": "Approval recorded",
  "incident.candidate_rejected": "Rejection recorded",
  "incident.merged": "Merge recorded",
  "incident.split": "Split recorded",
};
const label = (type: string) => EVENT_LABELS[type] ?? type.replace(/[._]/g, " ");

function MembersTable({ members, canManage, selected, onToggle, onReprocess }: {
  members: IncidentMember[];
  canManage: boolean;
  selected: Set<string>;
  onToggle: (reference: string) => void;
  onReprocess: (reference: string) => void;
}) {
  if (members.length === 0) return <EmptyState icon={Users} title="No active complaints">All complaints have been split out or merged.</EmptyState>;
  return (
    <div className="overflow-x-auto rounded-lg border">
      <table className="w-full min-w-[820px] text-left text-sm">
        <caption className="sr-only">Complaints in this incident</caption>
        <thead className="bg-muted/60 text-xs uppercase tracking-wider text-muted-foreground">
          <tr>
            {canManage ? <th scope="col" className="px-4 py-3"><span className="sr-only">Select for split</span></th> : null}
            {["Complaint", "Domain", "Distance from centre", "GPS accuracy", "Received", "Status", "Joined"].map((h) => <th key={h} scope="col" className="px-4 py-3 font-semibold">{h}</th>)}
            {canManage ? <th scope="col" className="px-4 py-3 font-semibold">Actions</th> : null}
          </tr>
        </thead>
        <tbody>
          {members.map((m) => (
            <tr key={m.reference} className="border-t align-top">
              {canManage ? (
                <td className="px-4 py-3">
                  <input type="checkbox" className="size-4" aria-label={`Select ${m.reference} for split`}
                    checked={selected.has(m.reference)} onChange={() => onToggle(m.reference)} />
                </td>
              ) : null}
              <td className="px-4 py-3">
                <p className="font-mono font-semibold">{m.reference}</p>
                <p className="max-w-xs text-xs text-muted-foreground">{m.description_excerpt}</p>
              </td>
              <td className="px-4 py-3">{domainLabel(m.domain)}</td>
              <td className="px-4 py-3">{formatDistance(m.distance_from_centroid_m)}</td>
              <td className="px-4 py-3">{m.gps_accuracy_m === null ? "Not recorded" : `±${Math.round(m.gps_accuracy_m)} m`}</td>
              <td className="px-4 py-3 text-muted-foreground">{formatTime(m.received_at)}</td>
              <td className="px-4 py-3">
                <p>{STATUS_LABELS[m.status] ?? m.status}</p>
                <p className="text-xs text-muted-foreground">AI: {AI_LABELS[m.ai_status] ?? m.ai_status}</p>
              </td>
              <td className="px-4 py-3 text-xs"><span className="capitalize">{m.membership_source}</span><br />{formatTime(m.joined_at)}</td>
              {canManage ? (
                <td className="px-4 py-3">
                  <Button size="sm" variant="outline" onClick={() => onReprocess(m.reference)}><RefreshCw />Reprocess AI</Button>
                </td>
              ) : null}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function CandidatesList({ candidates, base }: { candidates: Candidate[]; base: string }) {
  if (candidates.length === 0) return <p className="text-sm text-muted-foreground">No correlation candidates involve this incident.</p>;
  return (
    <ul className="space-y-2">
      {candidates.map((c) => (
        <li key={c.id} className="flex flex-wrap items-center justify-between gap-3 rounded-md border p-3 text-sm">
          <div>
            <p className="font-mono font-semibold">{c.complaint.reference} ↔ {c.related_complaint.reference}</p>
            <p className="text-xs text-muted-foreground">
              Heuristic score {formatPercent(c.total_score)}/100 · {formatDistance(c.distance_m)} apart{c.cross_category ? " · cross-category" : ""}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Badge tone={CANDIDATE_STATUS[c.status].tone}>{CANDIDATE_STATUS[c.status].label}</Badge>
            <Button asChild size="sm" variant="outline"><Link to={`${base}/correlations/${c.id}`}>Open breakdown</Link></Button>
          </div>
        </li>
      ))}
    </ul>
  );
}

function Timeline({ items }: { items: HistoryEntry[] }) {
  if (items.length === 0) return <p className="text-sm text-muted-foreground">No history recorded yet.</p>;
  return (
    <ol className="space-y-4 border-l pl-4">
      {items.map((item, index) => (
        <li key={`${item.created_at}-${index}`} className="relative">
          <span className="absolute -left-[21px] top-1.5 size-2.5 rounded-full bg-primary" aria-hidden="true" />
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <p className="font-semibold capitalize">{label(item.type)}</p>
            <time className="text-xs text-muted-foreground" dateTime={item.created_at}>{formatTime(item.created_at)}</time>
          </div>
          <p className="text-xs text-muted-foreground">{item.kind === "audit" ? "Audit log" : "Incident event"} · by {item.actor_type}</p>
          {item.reason ? <p className="mt-1 text-sm">Reason: {item.reason}</p> : null}
        </li>
      ))}
    </ol>
  );
}

/** Screen 16: incident detail with members, candidates, history and supervisor actions. */
export function IncidentDetail() {
  const { reference = "" } = useParams();
  const base = useConsoleBase();
  const navigate = useNavigate();
  const { user } = useAuth();
  const canManage = canManageIncidents(user?.role);

  const [detail, setDetail] = useState<Detail | null>(null);
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [history, setHistory] = useState<HistoryEntry[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [dialog, setDialog] = useState<"merge" | "split" | null>(null);
  const [reprocessRef, setReprocessRef] = useState<string | null>(null);
  const [target, setTarget] = useState("");
  const [mode, setMode] = useState<"new_incident" | "standalone">("new_incident");

  const load = useCallback(async () => {
    setError(null);
    try {
      const [d, c, h] = await Promise.all([
        incidentsService.get(reference),
        incidentsService.candidates(reference),
        incidentsService.history(reference),
      ]);
      setDetail(d);
      setCandidates(c);
      setHistory(h.items);
      setSelected(new Set());
    } catch (caught) {
      setError(workflowErrorMessage(caught));
    }
  }, [reference]);

  useEffect(() => {
    setDetail(null);
    void load();
  }, [load]);

  function toggle(ref: string) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(ref)) next.delete(ref);
      else next.add(ref);
      return next;
    });
  }

  if (error && !detail) return <ErrorState message={error} onRetry={load} />;
  if (!detail) return <LoadingScreen label="Loading incident" />;

  const open = detail.status === "open";
  const targetValid = target.trim().length > 0 && target.trim().toUpperCase() !== detail.reference;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            {open ? <Badge tone="info">Open</Badge> : detail.status === "closed" ? <Badge tone="success">Closed</Badge>
              : <Badge>Merged{detail.merged_into_reference ? ` into ${detail.merged_into_reference}` : ""}</Badge>}
            {detail.pending_candidates > 0 ? <Badge tone="warning">{detail.pending_candidates} pending proposal{detail.pending_candidates === 1 ? "" : "s"}</Badge> : null}
          </div>
          <h1 className="mt-2 font-mono text-3xl font-bold">{detail.reference}</h1>
          <p className="text-muted-foreground">{detail.title}</p>
          <div className="mt-2 flex flex-wrap gap-1">{detail.domains.map((d) => <Badge key={d}>{domainLabel(d)}</Badge>)}</div>
        </div>
        <div className="flex flex-wrap gap-2">
          {detail.pending_candidates > 0 ? <Button asChild><Link to={`${base}/correlations`}>Review proposals</Link></Button> : null}
          {detail.status !== "merged" ? (
            <>
              <Button asChild variant="outline"><Link to={`${base}/incidents/${detail.reference}/repair`}><Wrench />Repair plan</Link></Button>
              <Button asChild variant="outline"><Link to={`${base}/incidents/${detail.reference}/closure`}>Closure</Link></Button>
            </>
          ) : null}
          {canManage && open ? (
            <>
              <Button variant="outline" onClick={() => setDialog("merge")}><GitMerge />Merge into…</Button>
              <Button variant="outline" disabled={selected.size === 0} onClick={() => setDialog("split")}
                title={selected.size === 0 ? "Select complaints in the table first" : undefined}>
                <Scissors />Split selected ({selected.size})
              </Button>
            </>
          ) : null}
        </div>
      </div>

      <GroupingNote text={detail.note} />
      {notice ? <InlineAlert tone="success">{notice}</InlineAlert> : null}
      {error ? <InlineAlert>{error}</InlineAlert> : null}

      <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div className="min-w-0 space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Grouped citizen complaints ({detail.complaints.length})</CardTitle>
              <CardDescription>
                Sanitized summaries. Reporter identity and evidence are not shown here. Locations are rounded to about 10 m.
                {detail.centroid_latitude !== null && detail.centroid_longitude !== null
                  ? ` Incident centre ≈ ${detail.centroid_latitude.toFixed(4)}, ${detail.centroid_longitude.toFixed(4)}.` : ""}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <MembersTable members={detail.complaints} canManage={canManage && open} selected={selected}
                onToggle={toggle} onReprocess={setReprocessRef} />
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Correlation candidates</CardTitle>
              <CardDescription>Scores are explainable heuristics, not probabilities.</CardDescription>
            </CardHeader>
            <CardContent><CandidatesList candidates={candidates} base={base} /></CardContent>
          </Card>
        </div>
        <div className="min-w-0 space-y-6">
          <IntelligenceSummaryPanel reference={detail.reference} base={base} />
          <Card className="h-fit">
            <CardHeader>
              <CardTitle className="flex items-center gap-2"><History className="size-4" aria-hidden="true" />History and audit</CardTitle>
            </CardHeader>
            <CardContent><Timeline items={history} /></CardContent>
          </Card>
        </div>
      </div>

      <ReasonDialog
        open={dialog === "merge"}
        onOpenChange={(value) => { setDialog(value ? "merge" : null); if (!value) setTarget(""); }}
        title={`Merge ${detail.reference}`}
        description="All active complaints move to the target incident. Membership history is kept."
        submitLabel="Merge incident"
        extraValid={targetValid}
        onSubmit={async (reason) => {
          const result = await incidentsService.merge(detail.reference, target, reason);
          setNotice(`Merged ${result.moved_complaints.length} complaint(s) into ${result.target_reference}.`);
          navigate(`${base}/incidents/${encodeURIComponent(result.target_reference)}`);
        }}
      >
        <div className="space-y-2">
          <Label htmlFor="merge-target">Target incident reference</Label>
          <Input id="merge-target" placeholder="INC-2026-XXXXXXXX" maxLength={20} value={target}
            onChange={(e) => setTarget(e.target.value)} aria-invalid={target && !targetValid ? "true" : undefined} />
          {target && !targetValid ? <p className="text-sm text-critical">Choose a different incident.</p> : null}
        </div>
      </ReasonDialog>

      <ReasonDialog
        open={dialog === "split"}
        onOpenChange={(value) => setDialog(value ? "split" : null)}
        title={`Split ${selected.size} complaint(s) from ${detail.reference}`}
        description={[...selected].join(", ")}
        submitLabel="Split complaints"
        extraValid={selected.size > 0}
        onSubmit={async (reason) => {
          const result = await incidentsService.split(detail.reference, [...selected], mode, reason);
          setNotice(result.new_incident_reference
            ? `Moved ${result.removed_complaints.length} complaint(s) to new incident ${result.new_incident_reference}.`
            : `Removed ${result.removed_complaints.length} complaint(s); they are now standalone.`);
          await load();
        }}
      >
        <div className="space-y-2">
          <Label htmlFor="split-mode">After splitting</Label>
          <Select id="split-mode" value={mode} onChange={(e) => setMode(e.target.value as typeof mode)}>
            <option value="new_incident">Group them in a new incident</option>
            <option value="standalone">Leave them as standalone complaints</option>
          </Select>
        </div>
      </ReasonDialog>

      <ReasonDialog
        open={reprocessRef !== null}
        onOpenChange={(value) => { if (!value) setReprocessRef(null); }}
        title={`Reprocess ${reprocessRef ?? ""}`}
        description="Queues a new advisory AI analysis version. Stored evidence is reused, earlier analyses are kept and only failed or missing steps rerun."
        submitLabel="Queue reprocessing"
        onSubmit={async (reason) => {
          if (!reprocessRef) return;
          const result = await incidentsService.reprocess(reprocessRef, reason);
          setNotice(`Reprocessing queued for ${result.reference} as analysis version ${result.analysis_version}.`);
          await load();
        }}
      />
    </div>
  );
}
