import { ArrowRight, Sparkles } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { ErrorState, LoadingScreen } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { workflowErrorMessage } from "@/features/incidents/shared";
import { intelligenceService } from "@/services/intelligenceService";
import type { IntelligenceSummary as Summary } from "@/types/intelligence";

import {
  BandBadge, HYPOTHESIS_BADGE, PRIORITY_LABEL, ReanalyzeButton, SafetyOverrideBanner, StaleBanner, StateNotice, STRENGTH_TONE,
} from "./IntelligenceStates";

export const POLL_MS = 5000;

/** Loads the summary and polls while a job is queued or running. */
export function useIntelligenceSummary(reference: string) {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      setSummary(await intelligenceService.summary(reference));
      setError(null);
    } catch (caught) {
      setError(workflowErrorMessage(caught));
    }
  }, [reference]);
  useEffect(() => {
    setSummary(null);
    void load();
  }, [load]);
  const active = summary?.job_status !== null && summary?.job_status !== undefined;
  useEffect(() => {
    if (!active) return undefined;
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [active, load]);
  return { summary, error, reload: load };
}

/** Screen 16 panel: intelligence summary inside the incident detail page. */
export function IntelligenceSummaryPanel({ reference, base }: { reference: string; base: string }) {
  const { summary, error, reload } = useIntelligenceSummary(reference);
  const link = (tab: string) => `${base}/incidents/${encodeURIComponent(reference)}/intelligence/${tab}`;

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div>
          <CardTitle className="flex items-center gap-2"><Sparkles className="size-4 text-lime" aria-hidden="true" />Incident intelligence</CardTitle>
          <CardDescription>AI-assisted and advisory. It cannot change status, approval, assignment or closure.</CardDescription>
        </div>
        {summary ? <ReanalyzeButton summary={summary} onQueued={reload} /> : null}
      </CardHeader>
      <CardContent className="space-y-4">
        {error && !summary ? <ErrorState message={error} onRetry={reload} /> : !summary ? <LoadingScreen label="Loading intelligence" /> : (
          <>
            <StateNotice summary={summary} />
            <StaleBanner summary={summary} />
            <SafetyOverrideBanner message={summary.priority?.safety_message} />
            {summary.priority ? (
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className="font-semibold">Priority</span>
                <BandBadge band={summary.priority.band} score={summary.priority.score} />
                <span className="text-xs text-muted-foreground">{PRIORITY_LABEL}</span>
              </div>
            ) : null}
            {summary.top_hypotheses.length > 0 ? (
              <ul className="space-y-2" aria-label="Top hypotheses">
                {summary.top_hypotheses.map((h) => (
                  <li key={h.title} className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-3 text-sm">
                    <span className="font-medium">{h.title}</span>
                    <span className="flex gap-1">
                      <Badge tone={STRENGTH_TONE[h.evidence_strength] ?? "neutral"}>{h.evidence_strength} evidence</Badge>
                      <Badge tone="warning">{HYPOTHESIS_BADGE}</Badge>
                    </span>
                  </li>
                ))}
              </ul>
            ) : null}
            {summary.version !== null ? (
              <dl className="grid grid-cols-2 gap-2 text-xs text-muted-foreground sm:grid-cols-4">
                <div><dt>Sources cited</dt><dd className="text-base font-semibold text-foreground">{summary.counts.citations}</dd></div>
                <div><dt>Graph edges</dt><dd className="text-base font-semibold text-foreground">{summary.counts.graph_edges}</dd></div>
                <div><dt>Hypotheses</dt><dd className="text-base font-semibold text-foreground">{summary.counts.hypotheses}</dd></div>
                <div><dt>Conditional risks</dt><dd className="text-base font-semibold text-foreground">{summary.counts.candidate_risks}</dd></div>
              </dl>
            ) : null}
            {summary.version !== null ? (
              <div className="flex flex-wrap gap-2">
                <Button asChild size="sm"><Link to={link("graph")}>Open intelligence graph<ArrowRight /></Link></Button>
                <Button asChild size="sm" variant="outline"><Link to={link("hypotheses")}>Hypotheses</Link></Button>
                <Button asChild size="sm" variant="outline"><Link to={link("risks")}>Risks &amp; priority</Link></Button>
                <Button asChild size="sm" variant="outline"><Link to={link("evidence")}>Evidence &amp; references</Link></Button>
              </div>
            ) : null}
            {summary.version !== null ? (
              <p className="text-xs text-muted-foreground">
                Version {summary.version}{summary.model_name ? ` · model ${summary.model_name}` : ""}{summary.prompt_version ? ` · ${summary.prompt_version}` : ""}
              </p>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  );
}
