import { ArrowLeft } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { Link, NavLink, useParams } from "react-router-dom";

import { ErrorState, InlineAlert, LoadingScreen } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { IncidentTabs } from "@/features/incidents/IncidentTabs";
import { useConsoleBase, workflowErrorMessage } from "@/features/incidents/shared";
import { cn } from "@/lib/utils";
import { incidentsService } from "@/services/incidentsService";
import { intelligenceService } from "@/services/intelligenceService";
import type { IncidentMember } from "@/types";
import type { CitationsResponse, GraphResponse, HypothesesResponse, PriorityResponse, RisksResponse } from "@/types/intelligence";

import { BandBadge, GeneratedLine, ReanalyzeButton, StaleBanner, StateNotice } from "./IntelligenceStates";
import { useIntelligenceSummary } from "./IntelligenceSummary";
import { EvidenceReferences, HypothesesView, PriorityBreakdown, RisksList } from "./IntelligenceViews";

const IntelligenceGraph = lazy(() => import("./IntelligenceGraph"));

export const TABS = [
  { key: "graph", label: "How problems are connected" },
  { key: "evidence", label: "Reports & references" },
  { key: "hypotheses", label: "Possible causes" },
  { key: "risks", label: "Future risks & priority" },
] as const;
type TabKey = (typeof TABS)[number]["key"];

type TabData =
  | { tab: "graph"; graph: GraphResponse }
  | { tab: "evidence"; members: IncidentMember[]; citations: CitationsResponse }
  | { tab: "hypotheses"; hypotheses: HypothesesResponse }
  | { tab: "risks"; risks: RisksResponse; priority: PriorityResponse };

async function loadTab(tab: TabKey, reference: string, version: number | null): Promise<TabData> {
  switch (tab) {
    case "graph":
      return { tab, graph: await intelligenceService.graph(reference, version) };
    case "evidence": {
      const [members, citations] = await Promise.all([
        incidentsService.complaints(reference), intelligenceService.citations(reference, version),
      ]);
      return { tab, members, citations };
    }
    case "hypotheses":
      return { tab, hypotheses: await intelligenceService.hypotheses(reference, version) };
    case "risks": {
      const [risks, priority] = await Promise.all([
        intelligenceService.risks(reference, version), intelligenceService.priority(reference, version),
      ]);
      return { tab, risks, priority };
    }
  }
}

/** Screens 17-20: focused views of one incident analysis (the full page is IncidentAnalysisPage), real API results only. */
export function IntelligenceWorkspace() {
  const { reference = "", tab: rawTab = "graph" } = useParams();
  const tab: TabKey = (TABS.find((t) => t.key === rawTab)?.key ?? "graph");
  const base = useConsoleBase();
  const { summary, error, reload } = useIntelligenceSummary(reference);
  const [data, setData] = useState<TabData | null>(null);
  const [tabError, setTabError] = useState<string | null>(null);
  const version = summary?.version ?? null;

  const fetchTab = useCallback(async () => {
    setTabError(null);
    setData(null);
    try {
      setData(await loadTab(tab, reference, version));
    } catch (caught) {
      setTabError(workflowErrorMessage(caught));
    }
  }, [tab, reference, version]);

  useEffect(() => {
    if (version !== null) void fetchTab();
  }, [version, fetchTab]);

  const detailPath = `${base}/incidents/${encodeURIComponent(reference)}`;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Button asChild variant="ghost" size="sm"><Link to={`${detailPath}/analysis`}><ArrowLeft />Back to Incident Analysis</Link></Button>
          <h1 className="mt-2 font-mono text-3xl font-bold">{reference.toUpperCase()}</h1>
          <p className="text-muted-foreground">Focused view of the incident analysis · advisory; field inspection confirms causes.</p>
          {summary ? <GeneratedLine summary={summary} /> : null}
        </div>
        {summary ? (
          <div className="flex flex-wrap items-center gap-2">
            {summary.priority ? <BandBadge band={summary.priority.band} score={summary.priority.score} /> : null}
            <ReanalyzeButton summary={summary} onQueued={reload} />
          </div>
        ) : null}
      </div>

      <IncidentTabs reference={reference.toUpperCase()} current="analysis" />
      <nav aria-label="Analysis views" className="flex flex-wrap gap-1">
        {TABS.map((t) => (
          <NavLink key={t.key} to={`${detailPath}/intelligence/${t.key}`}
            className={({ isActive }) => cn("rounded-md border px-3 py-1.5 text-sm", isActive ? "border-lime font-semibold" : "text-muted-foreground")}>
            {t.label}
          </NavLink>
        ))}
      </nav>

      {error && !summary ? <ErrorState message={error} onRetry={reload} /> : !summary ? <LoadingScreen label="Loading incident analysis" /> : (
        <>
          <StateNotice summary={summary} />
          <StaleBanner summary={summary} />
          {summary.version === null ? null : tabError ? <ErrorState message={tabError} onRetry={fetchTab} /> : !data ? (
            <LoadingScreen label="Loading section" />
          ) : data.tab === "graph" ? (
            <Suspense fallback={<LoadingScreen label="Loading graph" />}><IntelligenceGraph graph={data.graph} /></Suspense>
          ) : data.tab === "evidence" ? (
            <EvidenceReferences members={data.members} citations={data.citations.items} note={data.citations.note} />
          ) : data.tab === "hypotheses" ? (
            <HypothesesView items={data.hypotheses.items} />
          ) : (
            <div className="grid gap-6 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
              <Card>
                <CardHeader><CardTitle>Problems that could happen next</CardTitle></CardHeader>
                <CardContent><RisksList items={data.risks.items} /></CardContent>
              </Card>
              <Card className="h-fit">
                <CardHeader><CardTitle>Priority and its explanation</CardTitle></CardHeader>
                <CardContent><PriorityBreakdown priority={data.priority.priority} /></CardContent>
              </Card>
            </div>
          )}
          {summary.limitations.length > 0 ? (
            <InlineAlert tone="info">
              <span className="font-semibold">Limitations:</span>
              <ul className="mt-1 list-disc pl-5">{summary.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
            </InlineAlert>
          ) : null}
          <ul className="space-y-1 text-xs text-muted-foreground">{summary.notes.map((n) => <li key={n}>{n}</li>)}</ul>
        </>
      )}
    </div>
  );
}
