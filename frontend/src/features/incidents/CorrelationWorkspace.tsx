import { CheckCircle2, Loader2, ShieldAlert, XCircle } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { EmptyState, ErrorState, InlineAlert, LoadingScreen } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { formatTime } from "@/features/complaints/labels";
import { DOMAINS } from "@/features/domains";
import { cn } from "@/lib/utils";
import { incidentsService, validateReason, type CandidateFilters } from "@/services/incidentsService";
import type { Candidate, CandidateStatus, ComplaintBrief, ComponentScore, Paged, Role } from "@/types";
import { errorMessage } from "@/utils/messages";

import {
  CANDIDATE_STATUS, domainLabel, formatDistance, formatPercent, GroupingNote, Pagination, ReasonField, TechnicalDetails, useConsoleBase, workflowErrorMessage,
} from "./shared";
import { describeSignal, signalStrength, SIGNALS } from "./signals";

const PAGE_SIZE = 20;


function evidenceText(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") return Number.isInteger(value) ? String(value) : value.toFixed(3);
  if (typeof value === "string" || typeof value === "boolean") return String(value);
  return JSON.stringify(value);
}

/**
 * One signal: plain label and sentence first; the numeric score, weight, engine explanation and raw evidence sit in
 * Technical details. Without `signal`, the engine explanation is shown as the sentence. `inline` drops the collapsible
 * wrapper when the row is already inside a Technical details section.
 */
export function ComponentRow({ label, core, component, signal, technical, inline = false }: {
  label: string; core: boolean; component: ComponentScore | undefined; signal?: string; technical?: string; inline?: boolean;
}) {
  const missing = !component || component.missing || component.score === null;
  const score = missing ? 0 : component.score ?? 0;
  const pct = Math.round(score * 100);
  const evidence = component ? Object.entries(component.evidence ?? {}) : [];
  return (
    <li className="space-y-2 rounded-md border p-3" aria-label={label}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="font-semibold">{label}</p>
        {signal ? <Badge tone={signalStrength(component) === "Strong" ? "success" : "neutral"}>{signalStrength(component)}</Badge> : null}
      </div>
      {signal ? <p className="text-sm text-muted-foreground">{describeSignal(signal, component)}</p> : null}
      {missing ? (
        <div>
          <Badge tone="warning">missing — not counted as evidence</Badge>
          <p className="mt-1 text-xs text-muted-foreground">
            {core ? "Counted as 0 while keeping its weight." : "Excluded from the total rather than counted against the pair."}
          </p>
        </div>
      ) : (
        <div className="h-2 overflow-hidden rounded-full bg-muted" aria-hidden="true">
          <div className="h-full rounded-full bg-primary" style={{ width: `${pct}%` }} />
        </div>
      )}
      {!signal && component?.explanation ? <p className="text-sm text-muted-foreground">{component.explanation}</p> : null}
      <Technical inline={inline}>
        <p className="flex flex-wrap justify-between gap-2">
          <span>{technical ?? label}{missing ? "" : <> · <span className="font-mono">{pct}/100</span></>}</span>
          <span className="text-muted-foreground">
            Weight {component?.weight !== null && component?.weight !== undefined ? `${Math.round(component.weight * 100)}%` : "—"}
          </span>
        </p>
        {signal && component?.explanation ? <p className="text-muted-foreground">{component.explanation}</p> : null}
        {evidence.length > 0 ? (
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
            {evidence.map(([key, value]) => (
              <div key={key} className="contents">
                <dt className="text-muted-foreground">{key.replace(/_/g, " ")}</dt>
                <dd className="break-all font-mono">{evidenceText(value)}</dd>
              </div>
            ))}
          </dl>
        ) : null}
      </Technical>
    </li>
  );
}

function Technical({ inline, children }: { inline: boolean; children: ReactNode }) {
  return inline ? <div className="space-y-2 text-xs">{children}</div> : <TechnicalDetails>{children}</TechnicalDetails>;
}

function ComplaintCard({ title, complaint, incidentReference, base }: {
  title: string; complaint: ComplaintBrief; incidentReference: string | null; base: string;
}) {
  return (
    <div className="space-y-1 rounded-md border p-3 text-sm">
      <p className="text-xs uppercase tracking-wide text-muted-foreground">{title}</p>
      <p className="font-mono font-semibold">{complaint.reference}</p>
      <p className="text-xs"><Badge>{domainLabel(complaint.domain)}</Badge> · received {formatTime(complaint.received_at)}</p>
      <p className="text-muted-foreground">{complaint.description_excerpt}</p>
      <p className="text-xs">
        {incidentReference
          ? <>In incident <Link className="font-mono text-primary underline-offset-4 hover:underline" to={`${base}/incidents/${encodeURIComponent(incidentReference)}`}>{incidentReference}</Link></>
          : "Not grouped yet"}
      </p>
    </div>
  );
}

/** Decision controls. A reason is mandatory; officials cannot decide cross-category pairs. */
export function DecisionPanel({ candidate, role, onDecided }: {
  candidate: Candidate;
  role: Role | undefined;
  onDecided: (message: string, incidentReference: string | null) => void;
}) {
  const [reason, setReason] = useState("");
  const [reasonError, setReasonError] = useState<string | null>(null);
  const [serverError, setServerError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);

  useEffect(() => {
    setReason("");
    setReasonError(null);
    setServerError(null);
  }, [candidate.id]);

  if (candidate.status !== "proposed") {
    return (
      <div className="space-y-2 text-sm">
        <p><Badge tone={CANDIDATE_STATUS[candidate.status].tone}>{CANDIDATE_STATUS[candidate.status].label}</Badge></p>
        {candidate.decided_at ? <p className="text-muted-foreground">Decided {formatTime(candidate.decided_at)}</p> : null}
        {candidate.decision_reason ? <p>Reason: {candidate.decision_reason}</p> : null}
        {candidate.status === "not_eligible" ? <p className="text-muted-foreground">Recorded for transparency. The pair did not meet the grouping rules.</p> : null}
      </div>
    );
  }

  const officialBlocked = role === "official" && candidate.requires_supervisor;

  async function decide(action: "approve" | "reject") {
    const problem = validateReason(reason);
    setReasonError(problem);
    if (problem) return;
    setBusy(action);
    setServerError(null);
    try {
      const result = action === "approve"
        ? await incidentsService.approve(candidate.id, reason.trim())
        : await incidentsService.reject(candidate.id, reason.trim());
      const message = action === "approve"
        ? `Approved. Complaints grouped under ${result.incident_reference}${result.created_incident ? " (new incident)" : ""}.`
        : "Rejected. The complaints stay separate.";
      onDecided(message, result.incident_reference);
    } catch (caught) {
      setServerError(workflowErrorMessage(caught));
    } finally {
      setBusy(null);
    }
  }

  return (
    <form className="space-y-4" onSubmit={(e) => e.preventDefault()} noValidate aria-label="Decision">
      {candidate.requires_supervisor ? (
        <InlineAlert tone="info">
          <span className="flex gap-2"><ShieldAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            Cross-category proposal. Only a supervisor of an involved department or an administrator can decide it.</span>
        </InlineAlert>
      ) : null}
      {officialBlocked ? null : (
        <>
          <ReasonField label="Decision reason" value={reason} onChange={setReason} error={reasonError}
            hint="Recorded with your name and time in the audit log. Approval groups the reports only; it does not confirm a cause or authorize repairs." />
          {serverError ? <InlineAlert>{serverError}</InlineAlert> : null}
          <div className="grid gap-2 sm:grid-cols-2">
            <Button type="button" onClick={() => decide("approve")} disabled={busy !== null}>
              {busy === "approve" ? <Loader2 className="animate-spin" /> : <CheckCircle2 />}Approve grouping
            </Button>
            <Button type="button" variant="outline" onClick={() => decide("reject")} disabled={busy !== null}>
              {busy === "reject" ? <Loader2 className="animate-spin" /> : <XCircle />}Reject
            </Button>
          </div>
        </>
      )}
    </form>
  );
}

export function CandidateBreakdown({ candidate, role, base, onDecided }: {
  candidate: Candidate;
  role: Role | undefined;
  base: string;
  onDecided: (message: string, incidentReference: string | null) => void;
}) {
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle className="font-mono">{candidate.complaint.reference} ↔ {candidate.related_complaint.reference}</CardTitle>
            <CardDescription>
              {formatDistance(candidate.distance_m)} apart · {candidate.best_domains?.map(domainLabel).join(" ↔ ") ?? "No category match"}
              {candidate.cross_category ? " · cross-category" : " · same category"}
            </CardDescription>
          </div>
          <p className="text-right">
            <span className="block text-xs text-muted-foreground">Strength of connection</span>
            <span className="font-heading text-3xl font-bold text-primary">{formatPercent(candidate.total_score)}</span>
            <span className="text-sm text-muted-foreground"> / 100 (heuristic)</span>
          </p>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-3 md:grid-cols-2">
            <ComplaintCard title="New complaint" complaint={candidate.complaint} incidentReference={candidate.complaint_incident_reference} base={base} />
            <ComplaintCard title="Related complaint" complaint={candidate.related_complaint} incidentReference={candidate.related_incident_reference} base={base} />
          </div>
          <p role="note" className="rounded-md border border-warning/40 bg-warning/10 p-3 text-sm">{candidate.note}</p>
          <ul className="space-y-3" aria-label="Score components">
            {SIGNALS.map((c) => <ComponentRow key={c.key} label={c.label} technical={c.technical} signal={c.key} core={c.core} component={candidate.components[c.key]} />)}
          </ul>
          <p className="text-xs text-muted-foreground">
            Engine {candidate.engine_version} · dependency rules {candidate.rules_version} · scored {formatTime(candidate.created_at)}
            {candidate.missing.length > 0 ? ` · missing signals: ${candidate.missing.join(", ")}` : ""}
          </p>
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Decision</CardTitle></CardHeader>
        <CardContent><DecisionPanel candidate={candidate} role={role} onDecided={onDecided} /></CardContent>
      </Card>
    </div>
  );
}

/** Screen 21: proposal queue and the selected candidate's explainable breakdown. */
export function CorrelationWorkspace() {
  const { candidateId } = useParams();
  const base = useConsoleBase();
  const navigate = useNavigate();
  const { user } = useAuth();
  const [filters, setFilters] = useState<CandidateFilters & { page: number; status: CandidateStatus; domain: string; cross: "" | "true" | "false" }>({
    status: "proposed", domain: "", cross: "", page: 1,
  });
  const [list, setList] = useState<Paged<Candidate> | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Candidate | null>(null);
  const [selectedError, setSelectedError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ message: string; incident: string | null } | null>(null);

  const loadList = useCallback(async () => {
    setListError(null);
    try {
      setList(await incidentsService.correlations({
        status: filters.status, domain: filters.domain || undefined, page: filters.page, page_size: PAGE_SIZE,
        cross_category: filters.cross === "" ? undefined : filters.cross === "true",
      }));
    } catch (caught) {
      setListError(errorMessage(caught));
    }
  }, [filters]);

  const loadSelected = useCallback(async () => {
    if (!candidateId) {
      setSelected(null);
      return;
    }
    setSelectedError(null);
    try {
      setSelected(await incidentsService.correlation(candidateId));
    } catch (caught) {
      setSelected(null);
      setSelectedError(workflowErrorMessage(caught));
    }
  }, [candidateId]);

  useEffect(() => {
    void loadList();
  }, [loadList]);
  useEffect(() => {
    void loadSelected();
  }, [loadSelected]);

  // Without an explicit selection, show the first queued item.
  const shown = candidateId ? selected : list?.items[0] ?? null;

  async function decided(message: string, incident: string | null) {
    setNotice({ message, incident });
    await Promise.all([loadList(), loadSelected()]);
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold">Correlation proposals</h1>
        <p className="mt-1 text-muted-foreground">Review why complaints look related. Scores are explainable heuristics, not probabilities.</p>
      </div>
      <GroupingNote />
      {notice ? (
        <InlineAlert tone="success">
          {notice.message}{" "}
          {notice.incident ? <Link className="font-semibold underline" to={`${base}/incidents/${encodeURIComponent(notice.incident)}`}>Open {notice.incident}</Link> : null}
        </InlineAlert>
      ) : null}

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
        <section aria-labelledby="queue-heading" className="min-w-0 space-y-3">
          <h2 id="queue-heading" className="text-lg font-semibold">Queue</h2>
          <form className="grid gap-2 sm:grid-cols-3 xl:grid-cols-1 2xl:grid-cols-3" onSubmit={(e) => e.preventDefault()} aria-label="Filter proposals">
            <Select aria-label="Decision status" value={filters.status} onChange={(e) => setFilters({ ...filters, status: e.target.value as CandidateStatus, page: 1 })}>
              {(Object.keys(CANDIDATE_STATUS) as CandidateStatus[]).map((s) => <option key={s} value={s}>{CANDIDATE_STATUS[s].label}</option>)}
            </Select>
            <Select aria-label="Category relation" value={filters.cross} onChange={(e) => setFilters({ ...filters, cross: e.target.value as typeof filters.cross, page: 1 })}>
              <option value="">Any category relation</option>
              <option value="false">Same category</option>
              <option value="true">Cross-category</option>
            </Select>
            <Select aria-label="Department" value={filters.domain} onChange={(e) => setFilters({ ...filters, domain: e.target.value, page: 1 })}>
              <option value="">All departments</option>
              {DOMAINS.map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
            </Select>
          </form>
          {listError ? <ErrorState message={listError} onRetry={loadList} /> : !list ? <LoadingScreen label="Loading proposals" /> : list.items.length === 0 ? (
            <EmptyState title="No proposals match">Nothing in your scope matches these filters.</EmptyState>
          ) : (
            <ul className="space-y-2">
              {list.items.map((c) => {
                const active = shown?.id === c.id;
                return (
                  <li key={c.id}>
                    <button type="button" aria-current={active ? "true" : undefined}
                      onClick={() => navigate(`${base}/correlations/${c.id}`)}
                      className={cn("w-full rounded-md border p-3 text-left text-sm hover:bg-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-ring",
                        active && "border-primary bg-muted")}>
                      <span className="flex items-center justify-between gap-2">
                        <span className="font-mono font-semibold">{c.complaint.reference} ↔ {c.related_complaint.reference}</span>
                        <span className="font-mono">{formatPercent(c.total_score)}</span>
                      </span>
                      <span className="mt-1 flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
                        {c.cross_category ? <Badge tone="warning">Cross-category</Badge> : <Badge>Same category</Badge>}
                        {c.missing.length > 0 ? <Badge>{c.missing.length} missing signal{c.missing.length === 1 ? "" : "s"}</Badge> : null}
                        <span>{formatDistance(c.distance_m)} apart</span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          {list ? <Pagination page={filters.page} pageSize={PAGE_SIZE} total={list.total} noun="proposal" onPage={(page) => setFilters({ ...filters, page })} /> : null}
        </section>

        <section aria-label="Selected proposal" className="min-w-0">
          {selectedError ? <ErrorState message={selectedError} onRetry={loadSelected} />
            : candidateId && !selected ? <LoadingScreen label="Loading score breakdown" />
              : shown ? <CandidateBreakdown candidate={shown} role={user?.role} base={base} onDecided={decided} />
                : <EmptyState title="No proposal selected">Choose a proposal from the queue to see its score breakdown.</EmptyState>}
        </section>
      </div>
    </div>
  );
}
