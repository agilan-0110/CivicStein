import { ArrowRight, ClipboardCheck } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { ErrorState, InlineAlert, LoadingScreen } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatTime } from "@/features/complaints/labels";
import { ComponentRow } from "@/features/incidents/CorrelationWorkspace";
import { IncidentTabs } from "@/features/incidents/IncidentTabs";
import {
  CANDIDATE_STATUS, domainLabel, formatDistance, formatPercent, GroupingNote, TechnicalDetails, useConsoleBase, workflowErrorMessage,
} from "@/features/incidents/shared";
import { describeSignal, signalStrength, SIGNALS } from "@/features/incidents/signals";
import { cn } from "@/lib/utils";
import { incidentsService } from "@/services/incidentsService";
import { intelligenceService } from "@/services/intelligenceService";
import type { Candidate, IncidentDetail } from "@/types";
import type { CitationsResponse, GraphResponse, HypothesesResponse, PriorityResponse, RisksResponse } from "@/types/intelligence";

import { BandBadge, GeneratedLine, ReanalyzeButton, SafetyOverrideBanner, StaleBanner, StateNotice } from "./IntelligenceStates";
import { useIntelligenceSummary } from "./IntelligenceSummary";
import { HypothesesView, PriorityBreakdown, RisksList, SourceReferences } from "./IntelligenceViews";

const IntelligenceGraph = lazy(() => import("./IntelligenceGraph"));

type AnalysisResult = {
  graph: GraphResponse;
  hypotheses: HypothesesResponse;
  risks: RisksResponse;
  priority: PriorityResponse;
  citations: CitationsResponse;
};

const SECTIONS = [
  { id: "what-happened", label: "What happened?" },
  { id: "why-connected", label: "Why connected?" },
  { id: "possible-causes", label: "Possible causes" },
  { id: "graph", label: "How problems are connected" },
  { id: "future-risks", label: "Future risks" },
  { id: "priority", label: "Priority" },
  { id: "references", label: "Engineering references" },
  { id: "next-actions", label: "Next actions" },
] as const;

function Section({ id, title, description, children, className }: {
  id: string; title: string; description?: ReactNode; children: ReactNode; className?: string;
}) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className={cn("min-w-0 scroll-mt-6 space-y-4 rounded-lg border bg-card p-4 sm:p-6", className)}>
      <div>
        <h2 id={`${id}-title`} className="text-xl font-semibold">{title}</h2>
        {description ? <p className="mt-1 text-sm text-muted-foreground">{description}</p> : null}
      </div>
      {children}
    </section>
  );
}

function WhatHappened({ detail, graph }: { detail: IncidentDetail; graph: GraphResponse | null }) {
  const reports = [...detail.complaints].sort((a, b) => a.received_at.localeCompare(b.received_at));
  const spread = Math.max(0, ...reports.map((r) => r.distance_from_centroid_m ?? 0));
  const matched = (kind: string) => (graph
    ? [...new Set(graph.edges.filter((e) => e.kind === "observed")
      .map((e) => graph.nodes.find((n) => n.id === e.target))
      .filter((n) => n?.kind === kind).map((n) => n!.label))]
    : []);
  const symptoms = matched("symptom");
  const assets = matched("asset");
  if (reports.length === 0) return <p className="text-sm text-muted-foreground">No active reports remain in this incident.</p>;
  return (
    <div className="space-y-4">
      <p className="text-sm">
        {reports.length} citizen report{reports.length === 1 ? "" : "s"} about {detail.domains.map(domainLabel).join(", ") || "an unclassified problem"},
        received {reports.length > 1 ? `between ${formatTime(reports[0].received_at)} and ${formatTime(reports[reports.length - 1].received_at)}` : formatTime(reports[0].received_at)}
        {reports.length > 1 ? `, all within about ${formatDistance(spread)} of the incident centre` : ""}.
      </p>
      {symptoms.length > 0 ? (
        <p className="text-sm"><span className="font-semibold">Matched to known symptoms:</span> {symptoms.join(", ")}</p>
      ) : null}
      {assets.length > 0 ? (
        <p className="text-sm"><span className="font-semibold">Infrastructure mentioned:</span> {assets.join(", ")}</p>
      ) : null}
      <ul className="grid gap-3 md:grid-cols-2 2xl:grid-cols-3" aria-label="Reports in this incident">
        {reports.map((m) => (
          <li key={m.reference} className="space-y-1 rounded-md border p-3 text-sm">
            <p className="flex flex-wrap items-center gap-2"><span className="font-mono font-semibold">{m.reference}</span><Badge>{domainLabel(m.domain)}</Badge></p>
            <p className="text-xs text-muted-foreground">{formatTime(m.received_at)} · {formatDistance(m.distance_from_centroid_m)} from centre</p>
            <p>{m.description_excerpt}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}

function ConnectionCard({ candidate, base }: { candidate: Candidate; base: string }) {
  const status = CANDIDATE_STATUS[candidate.status];
  return (
    <li className="space-y-3 rounded-lg border p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="font-mono text-sm font-semibold">{candidate.complaint.reference} ↔ {candidate.related_complaint.reference}</p>
          <p className="text-sm">
            Strength of connection: <strong>{formatPercent(candidate.total_score)}/100</strong>{" "}
            <span className="text-xs text-muted-foreground">(a heuristic, not a probability)</span>
          </p>
        </div>
        <div className="flex flex-wrap gap-1">
          <Badge tone={status.tone}>{status.label}</Badge>
          {candidate.cross_category ? (
            <Badge tone="warning">{candidate.status === "proposed" ? "Different departments · supervisor decides" : "Different departments"}</Badge>
          ) : null}
        </div>
      </div>
      <ul className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
        {SIGNALS.map((s) => (
          <li key={s.key} className="rounded-md border p-3 text-sm">
            <p className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium">{s.label}</span>
              <Badge tone={signalStrength(candidate.components[s.key]) === "Strong" ? "success" : "neutral"}>{signalStrength(candidate.components[s.key])}</Badge>
            </p>
            <p className="mt-1 text-xs text-muted-foreground">{describeSignal(s.key, candidate.components[s.key])}</p>
          </li>
        ))}
      </ul>
      <TechnicalDetails>
        <ul className="space-y-2" aria-label="Score components">
          {SIGNALS.map((s) => <ComponentRow key={s.key} label={s.technical} core={s.core} component={candidate.components[s.key]} inline />)}
        </ul>
        <p className="text-muted-foreground">Engine {candidate.engine_version} · dependency rules {candidate.rules_version} · scored {formatTime(candidate.created_at)}</p>
        <Link className="font-semibold underline-offset-4 hover:underline" to={`${base}/correlations/${candidate.id}`}>Open the full proposal review</Link>
      </TechnicalDetails>
    </li>
  );
}

type NextAction = { text: string; from: string };

function nextActions(result: AnalysisResult): NextAction[] {
  const seen = new Set<string>();
  const out: NextAction[] = [];
  const add = (text: string, from: string) => {
    const key = text.trim().toLowerCase();
    if (!key || seen.has(key)) return;
    seen.add(key);
    out.push({ text: text.trim(), from });
  };
  for (const h of result.hypotheses.items) for (const i of h.recommended_inspections) add(i, `to check possible cause ${h.index}`);
  for (const r of result.risks.items) if (r.recommended_action) add(r.recommended_action, `to prevent: ${r.consequence}`);
  return out;
}

/** Full-width incident analysis: plain-language sections built from the stored result for one version. */
export function IncidentAnalysisPage() {
  const { reference = "" } = useParams();
  const display = reference.toUpperCase();
  const base = useConsoleBase();
  const root = `${base}/incidents/${encodeURIComponent(reference)}`;
  const { summary, error: summaryError, reload } = useIntelligenceSummary(reference);
  const [detail, setDetail] = useState<IncidentDetail | null>(null);
  const [candidates, setCandidates] = useState<Candidate[] | null>(null);
  const [incidentError, setIncidentError] = useState<string | null>(null);
  const [result, setResult] = useState<AnalysisResult | null>(null);
  const [resultError, setResultError] = useState<string | null>(null);
  const version = summary?.version ?? null;

  const loadIncident = useCallback(async () => {
    setIncidentError(null);
    try {
      const [d, c] = await Promise.all([incidentsService.get(reference), incidentsService.candidates(reference)]);
      setDetail(d);
      setCandidates(c);
    } catch (caught) {
      setIncidentError(workflowErrorMessage(caught));
    }
  }, [reference]);
  useEffect(() => { void loadIncident(); }, [loadIncident]);

  const loadResult = useCallback(async () => {
    if (version === null) {
      setResult(null);
      return;
    }
    setResultError(null);
    try {
      const [graph, hypotheses, risks, priority, citations] = await Promise.all([
        intelligenceService.graph(reference, version),
        intelligenceService.hypotheses(reference, version),
        intelligenceService.risks(reference, version),
        intelligenceService.priority(reference, version),
        intelligenceService.citations(reference, version),
      ]);
      setResult({ graph, hypotheses, risks, priority, citations });
    } catch (caught) {
      setResultError(workflowErrorMessage(caught));
    }
  }, [reference, version]);
  useEffect(() => { void loadResult(); }, [loadResult]);

  const actions = useMemo(() => (result ? nextActions(result) : []), [result]);
  const open = detail?.status === "open";
  const shownCandidates = (candidates ?? []).filter((c) => c.status !== "not_eligible");

  function jump(id: string) {
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  const resultBody = (render: (r: AnalysisResult) => ReactNode) =>
    version === null ? <p className="text-sm text-muted-foreground">Available once an analysis version has finished.</p>
      : resultError ? <ErrorState message={resultError} onRetry={loadResult} />
        : !result ? <LoadingScreen label="Loading analysis" /> : render(result);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="font-mono text-3xl font-bold">{display}</h1>
          {detail ? <p className="text-muted-foreground">{detail.title}</p> : null}
          <p className="mt-1 max-w-3xl text-sm text-muted-foreground">
            Incident analysis is AI-assisted and advisory. It cannot change status, approval, assignment or closure, and a field inspection confirms causes.
          </p>
          {summary ? <GeneratedLine summary={summary} className="mt-1 text-xs text-muted-foreground" /> : null}
        </div>
        {summary ? (
          <div className="flex flex-wrap items-center gap-2">
            {summary.priority ? <BandBadge band={summary.priority.band} score={summary.priority.score} /> : null}
            {open ? <ReanalyzeButton summary={summary} onQueued={reload} /> : null}
          </div>
        ) : null}
      </div>

      <IncidentTabs reference={display} current="analysis" merged={detail?.status === "merged"} />

      <nav aria-label="On this page" className="flex flex-wrap gap-2">
        {SECTIONS.map((s) => (
          <a key={s.id} href={`#${s.id}`} onClick={(e) => { e.preventDefault(); jump(s.id); }}
            className="rounded-full border px-3 py-1 text-xs text-muted-foreground hover:border-primary hover:text-foreground">
            {s.label}
          </a>
        ))}
      </nav>

      {summaryError && !summary ? <ErrorState message={summaryError} onRetry={reload} /> : !summary ? <LoadingScreen label="Loading incident analysis" /> : (
        <>
          <StateNotice summary={summary} />
          <StaleBanner summary={summary} />
          <SafetyOverrideBanner message={summary.priority?.safety_message} />
          {detail && !open ? (
            <InlineAlert tone="info">This incident is {detail.status}. Its last analysis is kept for the record and cannot be reanalyzed.</InlineAlert>
          ) : null}

          <Section id="what-happened" title="What happened?"
            description="Sanitized summaries of the citizen reports. Reporter identity and private evidence are not shown.">
            {incidentError ? <ErrorState message={incidentError} onRetry={loadIncident} /> : !detail ? <LoadingScreen label="Loading reports" /> : (
              <WhatHappened detail={detail} graph={result?.graph ?? null} />
            )}
          </Section>

          <Section id="why-connected" title="Why might these reports be connected?"
            description="Each pair of reports is compared on a few simple signals. A strong connection is a reason to investigate together, not proof of a shared cause.">
            {incidentError ? null : candidates === null ? <LoadingScreen label="Loading connections" /> : shownCandidates.length === 0 ? (
              <p className="text-sm text-muted-foreground">No pairwise comparison is recorded for this incident. It may have been created from a single report or by a staff decision.</p>
            ) : (
              <ul className="space-y-3">{shownCandidates.map((c) => <ConnectionCard key={c.id} candidate={c} base={base} />)}</ul>
            )}
            <GroupingNote text={detail?.note} />
          </Section>

          <Section id="possible-causes" title="Possible underlying causes"
            description="Suggestions grounded in engineering references and known connections between problems. Each one stays unverified until a field inspection checks it.">
            {resultBody((r) => <HypothesesView items={r.hypotheses.items} />)}
          </Section>

          <Section id="graph" title="How problems are connected"
            description={<>An interactive map of the reports, possible causes and what could follow. <Link className="underline underline-offset-4" to={`${root}/intelligence/graph`}>Open the focused graph view</Link></>}>
            {resultBody((r) => <Suspense fallback={<LoadingScreen label="Loading graph" />}><IntelligenceGraph graph={r.graph} /></Suspense>)}
          </Section>

          <div className="grid gap-6 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
            <Section id="future-risks" title="Potential future risks"
              description="Problems that could happen next if conditions are met. Scenarios, not forecasts or probabilities.">
              {resultBody((r) => <RisksList items={r.risks.items} />)}
            </Section>
            <Section id="priority" title="Priority and its explanation" className="h-fit">
              {resultBody((r) => <PriorityBreakdown priority={r.priority.priority} />)}
            </Section>
          </div>

          <Section id="references" title="Supporting engineering references"
            description={result?.citations.note ?? "Engineering sources found for this result, with publisher, section and page."}>
            {resultBody((r) => <SourceReferences citations={r.citations.items} />)}
          </Section>

          <Section id="next-actions" title="Recommended next actions"
            description="Suggestions from the analysis. A supervisor approves the repair plan before any department task is created.">
            {resultBody(() => (
              actions.length === 0 ? (
                <p className="text-sm text-muted-foreground">No specific inspection or action was suggested. Start with a field inspection of the reported location.</p>
              ) : (
                <ol className="space-y-2">
                  {actions.map((a, i) => (
                    <li key={a.text} className="flex gap-3 rounded-md border p-3 text-sm">
                      <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold">{i + 1}</span>
                      <span>{a.text} <span className="text-xs text-muted-foreground">({a.from})</span></span>
                    </li>
                  ))}
                </ol>
              )
            ))}
            {detail?.status !== "merged" ? (
              <div className="flex flex-wrap gap-2">
                <Button asChild><Link to={`${root}/repair`}><ClipboardCheck />Go to Repair Plan<ArrowRight /></Link></Button>
              </div>
            ) : null}
          </Section>

          {summary.limitations.length > 0 ? (
            <InlineAlert tone="info">
              <span className="font-semibold">Limitations:</span>
              <ul className="mt-1 list-disc pl-5">{summary.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
            </InlineAlert>
          ) : null}
          {summary.notes.length > 0 ? <ul className="space-y-1 text-xs text-muted-foreground">{summary.notes.map((n) => <li key={n}>{n}</li>)}</ul> : null}
        </>
      )}
    </div>
  );
}
