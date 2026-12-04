import { AlertTriangle, Loader2, RefreshCw, ShieldAlert, Sparkles } from "lucide-react";
import { useState } from "react";

import { EmptyState, InlineAlert } from "@/components/States";
import { formatTime } from "@/features/complaints/labels";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ReasonDialog } from "@/features/incidents/shared";
import { intelligenceService } from "@/services/intelligenceService";
import type { IntelligenceSummary, PriorityBand, Severity } from "@/types/intelligence";

export const HYPOTHESIS_BADGE = "Unverified — field inspection required";
export const RISK_LABEL = "Scenario-based conditional risk, not a forecast or probability";
export const PRIORITY_LABEL = "Heuristic priority, not an official commitment";

type Tone = "neutral" | "info" | "success" | "warning" | "critical" | "brand";

export const BAND_TONE: Record<PriorityBand, Tone> = { critical: "critical", high: "warning", moderate: "info", low: "neutral" };
export const SEVERITY_TONE: Record<Severity, Tone> = BAND_TONE;
export const STRENGTH_TONE: Record<string, Tone> = { strong: "success", moderate: "info", weak: "neutral" };

/** Plain-language provider failure reasons (codes from backend/app/intelligence/providers.py). */
export const PROVIDER_REASONS: Record<string, string> = {
  provider_rate_limited: "The free-tier AI provider rate limit was reached.",
  provider_invalid_json: "The AI model returned malformed structured output.",
  provider_timeout: "The AI provider did not respond in time.",
  provider_error: "The AI provider reported a server error.",
  model_unavailable: "The configured AI model is not available.",
  provider_context_too_long: "The incident context was too large for the AI model.",
  malformed_output: "The AI model's answer failed validation.",
};

export const COMPONENT_LABELS: Record<string, string> = {
  severity: "Severity",
  cascading_risk: "Problems that could happen next",
  public_safety: "Public safety",
  affected_population: "People affected",
  critical_infrastructure: "Critical infrastructure",
  recurrence: "Has happened here before",
  waiting_time: "Time already waiting",
};

const STALE_TEXT: Record<string, string> = {
  membership_changed: "complaints were added or removed since it was generated",
  reanalysis_requested: "an update was requested and has not finished yet",
  graph_version_changed: "the engineering relationships it relies on were updated",
  knowledge_version_changed: "the library of engineering references was updated",
  analysis_version_changed: "one of the reports was reprocessed",
};

export const staleText = (reasons: string[]) => reasons.map((r) => STALE_TEXT[r] ?? r.replace(/_/g, " ")).join("; ");

export function BandBadge({ band, score }: { band: PriorityBand | null | undefined; score?: number | null }) {
  if (!band) return <Badge>Unscored</Badge>;
  return (
    <Badge tone={BAND_TONE[band]} className="uppercase">
      {band}{score !== null && score !== undefined ? ` · ${score.toFixed(1)}/100` : ""}
    </Badge>
  );
}

/**
 * Message for every non-complete state, plus an "update in progress" notice when a reanalysis runs while an earlier
 * version is still shown (the API then reports that version's state with an active job).
 */
export function StateNotice({ summary }: { summary: IntelligenceSummary }) {
  const updating = summary.job_status !== null && summary.version !== null && summary.state !== "pending";
  return (
    <>
      {updating ? (
        <div role="status" className="flex items-center gap-3 rounded-lg border p-4 text-sm">
          <Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />
          An update (analysis version {summary.latest_version}) is {summary.job_status === "running" ? "running" : "queued"}. This page
          refreshes automatically; version {summary.version} stays visible until the update finishes.
        </div>
      ) : null}
      <StateBody summary={summary} />
    </>
  );
}

function StateBody({ summary }: { summary: IntelligenceSummary }) {
  switch (summary.state) {
    case "none":
      return (
        <EmptyState icon={Sparkles} title="No analysis yet">
          Analysis starts automatically when reports are grouped into this incident. Nothing here is simulated.
        </EmptyState>
      );
    case "pending":
      return (
        <div role="status" className="flex items-center gap-3 rounded-lg border p-4 text-sm">
          <Loader2 className="size-4 animate-spin" aria-hidden="true" />
          Analysis version {summary.latest_version} is {summary.job_status === "running" ? "running" : "queued"}. This page refreshes automatically.
        </div>
      );
    case "insufficient_evidence":
      return (
        <InlineAlert tone="info">
          More investigation needed: no relevant engineering reference or known connection between problems supported a possible
          cause. Priority is still shown. A field inspection should establish what is happening.
        </InlineAlert>
      );
    case "provider_failed":
      return (
        <InlineAlert>
          {PROVIDER_REASONS[summary.error_code ?? ""] ?? `The reasoning model was unavailable (${summary.error_code ?? "unknown error"}).`}{" "}
          Engineering references, known connections, standard future-risk wording and priority are still shown, but no
          possible causes. Automatic retries stopped after the attempt limit; an authorized official can request a
          reanalysis later.
        </InlineAlert>
      );
    case "failed":
      return <InlineAlert>Analysis failed ({summary.error_code ?? "internal error"}). An authorized official can request a reanalysis, or try again later.</InlineAlert>;
    default:
      return null;
  }
}

export function StaleBanner({ summary }: { summary: IntelligenceSummary }) {
  if (!summary.is_stale || summary.version === null) return null;
  return (
    <div role="note" className="flex gap-3 rounded-lg border border-warning/50 bg-warning/10 p-3 text-sm">
      <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
      <div className="space-y-1">
        <p>
          <strong>This analysis may be out of date.</strong> Version {summary.version}
          {summary.generated_at ? ` was generated ${formatTime(summary.generated_at)}` : ""}, and since then {staleText(summary.stale_reasons)}.
        </p>
        <p className="text-xs text-muted-foreground">
          Officials of an involved department, supervisors and administrators can use <em>Request reanalysis</em> (a reason
          is recorded). Until the new version finishes, this version stays visible. If the AI provider is unavailable, the
          update shows references, connections and priority without possible causes.
        </p>
      </div>
    </div>
  );
}

export function SafetyOverrideBanner({ message }: { message: string | null | undefined }) {
  if (!message) return null;
  return (
    <div role="alert" className="flex gap-3 rounded-lg border border-critical/60 bg-critical/10 p-3 text-sm">
      <ShieldAlert className="mt-0.5 size-4 shrink-0 text-critical" aria-hidden="true" />
      <p><strong>Safety override: critical.</strong> {message}</p>
    </div>
  );
}

export function ReanalyzeButton({ summary, onQueued }: { summary: IntelligenceSummary; onQueued: () => void }) {
  const [open, setOpen] = useState(false);
  const busy = summary.job_status !== null;
  return (
    <>
      <Button variant="outline" size="sm" disabled={busy} onClick={() => setOpen(true)}
        title={busy ? "An analysis is already queued or running" : undefined}>
        <RefreshCw />Request reanalysis
      </Button>
      <ReasonDialog
        open={open}
        onOpenChange={setOpen}
        title={`Reanalyze ${summary.incident_reference}`}
        description="Queues a new advisory analysis version. Requests are rate limited per person and per incident, and only open incidents can be reanalyzed. The current version stays visible until the new one finishes. It changes no incident status, approval, assignment or closure."
        submitLabel="Queue reanalysis"
        onSubmit={async (reason) => {
          await intelligenceService.generate(summary.incident_reference, reason);
          onQueued();
        }}
      />
    </>
  );
}

/** When and how the shown analysis was produced. */
export function GeneratedLine({ summary, className }: { summary: IntelligenceSummary; className?: string }) {
  if (summary.version === null) return null;
  return (
    <p className={className ?? "text-xs text-muted-foreground"}>
      Version {summary.version}
      {summary.generated_at ? ` · generated ${formatTime(summary.generated_at)}` : ""}
      {summary.model_name ? ` · model ${summary.model_name}` : ""}
    </p>
  );
}