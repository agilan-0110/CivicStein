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
  BandBadge, GeneratedLine, HYPOTHESIS_BADGE, PRIORITY_LABEL, ReanalyzeButton, SafetyOverrideBanner, StaleBanner, StateNotice, STRENGTH_TONE,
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

/** Screen 16 panel: compact incident analysis summary on the incident overview. */
/** `reanalyzable` is false for closed or merged incidents, which the server never reanalyzes. */
export function IntelligenceSummaryPanel({ reference, base, reanalyzable = true }: { reference: string; base: string; reanalyzable?: boolean }) {
  const { summary, error, reload } = useIntelligenceSummary(reference);
  const analysisPath = `${base}/incidents/${encodeURIComponent(reference)}/analysis`;

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div>
          <CardTitle className="flex items-center gap-2"><Sparkles className="size-4 text-lime" aria-hidden="true" />Incident analysis</CardTitle>
          <CardDescription>AI-assisted and advisory. It cannot change status, approval, assignment or closure.</CardDescription>
        </div>
        {summary && reanalyzable ? <ReanalyzeButton summary={summary} onQueued={reload} /> : null}
      </CardHeader>
      <CardContent className="space-y-4">
        {error && !summary ? <ErrorState message={error} onRetry={reload} /> : !summary ? <LoadingScreen label="Loading incident analysis" /> : (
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
              <div className="space-y-2">
                <p className="text-sm font-semibold">Possible underlying causes</p>
                <ul className="space-y-2" aria-label="Possible underlying causes">
                  {summary.top_hypotheses.map((h) => (
                    <li key={h.title} className="space-y-1 rounded-md border p-3 text-sm">
                      <p className="font-medium">{h.title}</p>
                      <p className="flex flex-wrap gap-1">
                        <Badge tone={STRENGTH_TONE[h.evidence_strength] ?? "neutral"}>{h.evidence_strength} support</Badge>
                        <Badge tone="warning">{HYPOTHESIS_BADGE}</Badge>
                      </p>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            {summary.version !== null ? (
              <dl className="grid grid-cols-2 gap-2 text-xs text-muted-foreground">
                <div><dt>Engineering references</dt><dd className="text-base font-semibold text-foreground">{summary.counts.citations}</dd></div>
                <div><dt>Known connections</dt><dd className="text-base font-semibold text-foreground">{summary.counts.graph_edges}</dd></div>
                <div><dt>Possible causes</dt><dd className="text-base font-semibold text-foreground">{summary.counts.hypotheses}</dd></div>
                <div><dt>Possible next problems</dt><dd className="text-base font-semibold text-foreground">{summary.counts.candidate_risks}</dd></div>
              </dl>
            ) : null}
            <Button asChild size="lg" className="w-full"><Link to={analysisPath}>View Incident Analysis<ArrowRight /></Link></Button>
            <GeneratedLine summary={summary} />
          </>
        )}
      </CardContent>
    </Card>
  );
}