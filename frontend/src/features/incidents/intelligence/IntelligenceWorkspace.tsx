import { ArrowLeft } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { Link, NavLink, useParams } from "react-router-dom";

import { ErrorState, InlineAlert, LoadingScreen } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useConsoleBase, workflowErrorMessage } from "@/features/incidents/shared";
import { cn } from "@/lib/utils";
import { incidentsService } from "@/services/incidentsService";
import { intelligenceService } from "@/services/intelligenceService";
import type { IncidentMember } from "@/types";
import type { CitationsResponse, GraphResponse, HypothesesResponse, PriorityResponse, RisksResponse } from "@/types/intelligence";

import { BandBadge, ReanalyzeButton, StaleBanner, StateNotice } from "./IntelligenceStates";
import { useIntelligenceSummary } from "./IntelligenceSummary";
import { EvidenceReferences, HypothesesView, PriorityBreakdown, RisksList } from "./IntelligenceViews";

const IntelligenceGraph = lazy(() => import("./IntelligenceGraph"));

export const TABS = [
  { key: "graph", label: "Intelligence graph" },
  { key: "evidence", label: "Evidence & references" },
  { key: "hypotheses", label: "Hypotheses" },
  { key: "risks", label: "Risks & priority" },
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

/** Screens 17-20: intelligence workspace for one master incident, using real API results only. */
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
          <Button asChild variant="ghost" size="sm"><Link to={detailPath}><ArrowLeft />Back to incident</Link></Button>
          <h1 className="mt-2 font-mono text-3xl font-bold">{reference.toUpperCase()}</h1>
          <p className="text-muted-foreground">Intelligence workspace · advisory analysis; field inspection confirms causes.</p>
        </div>
        {summary ? (
          <div className="flex flex-wrap items-center gap-2">
            {summary.priority ? <BandBadge band={summary.priority.band} score={summary.priority.score} /> : null}
            <ReanalyzeButton summary={summary} onQueued={reload} />
          </div>
        ) : null}
      </div>

      <nav aria-label="Intelligence sections" className="flex flex-wrap gap-1 border-b">
        <NavLink to={detailPath} end className="px-3 py-2 text-sm text-muted-foreground">Overview</NavLink>
        {TABS.map((t) => (
          <NavLink key={t.key} to={`${detailPath}/intelligence/${t.key}`}
            className={({ isActive }) => cn("border-b-2 px-3 py-2 text-sm", isActive ? "border-lime font-semibold" : "border-transparent text-muted-foreground")}>
            {t.label}
          </NavLink>
        ))}
      </nav>

      {error && !summary ? <ErrorState message={error} onRetry={reload} /> : !summary ? <LoadingScreen label="Loading intelligence" /> : (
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
                <CardHeader><CardTitle>Cascading risks</CardTitle></CardHeader>
                <CardContent><RisksList items={data.risks.items} /></CardContent>
              </Card>
              <Card className="h-fit">
                <CardHeader><CardTitle>Priority breakdown</CardTitle></CardHeader>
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
