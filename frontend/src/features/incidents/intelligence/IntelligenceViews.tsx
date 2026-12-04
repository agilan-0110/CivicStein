import { ExternalLink, FileText } from "lucide-react";

import { EmptyState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { formatTime } from "@/features/complaints/labels";
import { domainLabel, formatDistance, TechnicalDetails } from "@/features/incidents/shared";
import type { IncidentMember } from "@/types";
import type { Citation, Hypothesis, PriorityDetail, ResolvedRef, Risk } from "@/types/intelligence";

import { BandBadge, COMPONENT_LABELS, PRIORITY_LABEL, RISK_LABEL, SafetyOverrideBanner, SEVERITY_TONE, STRENGTH_TONE } from "./IntelligenceStates";

function RefChips({ label, refs }: { label: string; refs: ResolvedRef[] }) {
  if (refs.length === 0) return null;
  return (
    <div>
      <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{label}</p>
      <ul className="mt-1 flex flex-wrap gap-1">
        {refs.map((r) => (
          <li key={`${r.citation_id}-${r.underlying_id}`}>
            <Badge title={r.underlying_id}>{r.citation_id ? `${r.citation_id} · ` : ""}{r.label ?? r.underlying_id}</Badge>
          </li>
        ))}
      </ul>
    </div>
  );
}

function List({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div>
      <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{title}</p>
      <ul className="mt-1 list-disc space-y-1 pl-5 text-sm">{items.map((i) => <li key={i}>{i}</li>)}</ul>
    </div>
  );
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** Screen 19: possible underlying causes (AI suggestions, always unverified). */
export function HypothesesView({ items }: { items: Hypothesis[] }) {
  if (items.length === 0) {
    return (
      <EmptyState title="No possible causes in this result">
        The AI model held back, was unavailable, or no suggestion had a valid engineering reference or known connection. A field inspection can still establish the cause.
      </EmptyState>
    );
  }
  return (
    <div className="space-y-4">
      {items.map((h) => {
        const refs = h.citation_refs.map((r) => r.citation_id).filter(Boolean);
        return (
          <Card key={h.index}>
            <CardHeader>
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone="warning">{h.badge}</Badge>
                <Badge tone={STRENGTH_TONE[h.evidence_strength] ?? "neutral"}>{h.evidence_strength} support</Badge>
              </div>
              <CardTitle className="mt-2">Possible cause {h.index}: {h.title}</CardTitle>
              <CardDescription>{h.mechanism}</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <p className="text-xs text-muted-foreground">
                Supported by {plural(h.observation_refs.length, "report")}, {plural(h.citation_refs.length, "engineering reference")}
                {refs.length ? ` (${refs.join(", ")})` : ""} and {plural(h.edge_refs.length, "known connection")}.
              </p>
              <List title="Points against this explanation" items={h.contradicting_evidence} />
              <List title="Still unknown" items={h.missing_evidence} />
              <List title="Inspections that would confirm or rule it out" items={h.recommended_inspections} />
              <TechnicalDetails>
                <RefChips label="Observations (reports)" refs={h.observation_refs} />
                <RefChips label="Knowledge graph edges" refs={h.edge_refs} />
                <RefChips label="Engineering source citations" refs={h.citation_refs} />
                <p className="text-muted-foreground">Verification status: {h.verification_status.replace(/_/g, " ")}</p>
              </TechnicalDetails>
            </CardContent>
          </Card>
        );
      })}
      <p className="text-xs text-muted-foreground">
        Support is a qualitative count of supporting reports, engineering references and verified connections, not a probability.
        A possible cause stays unconfirmed until a field inspection checks it.
      </p>
    </div>
  );
}

/** Screen 20 (part 1): problems that could happen next (conditional scenarios). */
export function RisksList({ items }: { items: Risk[] }) {
  if (items.length === 0) {
    return (
      <EmptyState title="No possible next problems found">
        No known connection led from the reported problems to a further consequence. This does not guarantee that nothing else will happen.
      </EmptyState>
    );
  }
  return (
    <ul className="space-y-3">
      {items.map((r) => (
        <li key={r.candidate_ref} className="space-y-2 rounded-lg border p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="font-semibold">{r.consequence}</p>
            <div className="flex flex-wrap gap-1">
              <Badge tone={SEVERITY_TONE[r.severity]}>Severity {r.severity}</Badge>
              <Badge>Uncertainty {r.uncertainty}</Badge>
              {!r.selected_by_model ? <Badge>Standard wording</Badge> : null}
            </div>
          </div>
          <p className="text-sm">{r.summary}</p>
          {r.triggering_conditions.length > 0 ? <p className="text-xs text-muted-foreground">Could happen if: {r.triggering_conditions.join("; ")}</p> : null}
          {r.recommended_action ? <p className="text-sm"><span className="font-semibold">Recommended action:</span> {r.recommended_action}</p> : null}
          {r.uncertainty_note ? <p className="text-xs text-muted-foreground">{r.uncertainty_note}</p> : null}
          <p className="text-[11px] text-muted-foreground">{RISK_LABEL}</p>
          <TechnicalDetails>
            <p className="text-muted-foreground">
              {r.candidate_ref} · graph path edges: {r.edge_ids.join(" → ") || "none"} · severity cap {r.severity_cap}
              {r.selected_by_model ? " · selected by the reasoning model" : " · template wording (not selected by the model)"}
            </p>
            <RefChips label="Engineering source citations" refs={r.citation_refs} />
          </TechnicalDetails>
        </li>
      ))}
    </ul>
  );
}

const level = (score: number) => (score >= 0.67 ? "high" : score >= 0.34 ? "medium" : "low");

/** Plain reasons: the factors that contributed most to the weighted score. */
export function priorityReasons(priority: PriorityDetail, limit = 3): string[] {
  return Object.entries(priority.components)
    .filter(([, c]) => !c.missing && c.score !== null)
    .sort(([an, a], [bn, b]) => (b.score ?? 0) * b.weight - (a.score ?? 0) * a.weight || an.localeCompare(bn))
    .slice(0, limit)
    .map(([name, c]) => `${COMPONENT_LABELS[name] ?? name}: ${level(c.score ?? 0)}`);
}

/** Screen 20 (part 2): heuristic priority with a plain explanation and the scoring breakdown. */
export function PriorityBreakdown({ priority }: { priority: PriorityDetail | null }) {
  if (!priority) return <EmptyState title="No priority yet">Priority is computed when an analysis finishes.</EmptyState>;
  const reasons = priorityReasons(priority);
  return (
    <div className="space-y-3">
      <SafetyOverrideBanner message={priority.override?.message} />
      <div className="flex flex-wrap items-center gap-2">
        <BandBadge band={priority.band} score={priority.score} />
        {priority.override && priority.computed_band !== priority.band ? (
          <span className="text-xs text-muted-foreground">Raised by the safety rule; the weighted score alone gives {priority.computed_band}</span>
        ) : null}
      </div>
      {reasons.length > 0 ? (
        <div>
          <p className="text-sm font-semibold">Main reasons</p>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-sm">{reasons.map((r) => <li key={r}>{r}</li>)}</ul>
        </div>
      ) : null}
      {priority.missing_signals.length > 0 ? (
        <p className="text-xs text-muted-foreground">
          Missing signals: {priority.missing_signals.map((m) => COMPONENT_LABELS[m] ?? m).join(", ")}. Missing optional signals are left out of the score, not counted as zero.
        </p>
      ) : null}
      <p className="text-xs text-muted-foreground">{PRIORITY_LABEL}.</p>
      <TechnicalDetails label="Technical details: scoring breakdown">
        <p className="text-muted-foreground">Rules {priority.rules_version}. Weighted heuristic of the components below.</p>
        <ul className="space-y-2" aria-label="Priority components">
          {Object.entries(priority.components).map(([name, c]) => (
            <li key={name}>
              <div className="flex justify-between text-sm">
                <span>{COMPONENT_LABELS[name] ?? name} ({Math.round(c.weight * 100)}%, {c.kind})</span>
                <span>{c.missing ? "Missing" : `${Math.round((c.score ?? 0) * 100)}/100`}</span>
              </div>
              <div className="h-1.5 rounded bg-muted" aria-hidden="true">
                <div className="h-1.5 rounded bg-lime" style={{ width: `${c.missing ? 0 : Math.round((c.score ?? 0) * 100)}%` }} />
              </div>
              {c.evidence.length > 0 ? <p className="text-[11px] text-muted-foreground">{c.evidence.join("; ")}</p> : null}
            </li>
          ))}
        </ul>
      </TechnicalDetails>
    </div>
  );
}

const pages = (c: Citation) => (c.page_start === null ? null : c.page_end && c.page_end !== c.page_start ? `pp. ${c.page_start}–${c.page_end}` : `p. ${c.page_start}`);

/** Supporting engineering references for one stored result. */
export function SourceReferences({ citations }: { citations: Citation[] }) {
  if (citations.length === 0) {
    return <EmptyState icon={FileText} title="No engineering references">No sufficiently relevant engineering reference was found for this result.</EmptyState>;
  }
  return (
    <ul className="grid gap-3 lg:grid-cols-2">
      {citations.map((c) => (
        <li key={c.citation_id} className="rounded-md border p-3 text-sm">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <p className="font-semibold">{c.citation_id} · {c.title ?? c.source_id}</p>
            {c.url ? <a className="inline-flex items-center gap-1 text-xs underline" href={c.url} target="_blank" rel="noreferrer noopener">Source<ExternalLink className="size-3" aria-hidden="true" /></a> : null}
          </div>
          <p className="text-xs text-muted-foreground">{[c.publisher, c.section_path, pages(c)].filter(Boolean).join(" · ")}</p>
          <blockquote className="mt-2 border-l-2 border-lime pl-3 text-sm italic">“{c.excerpt}”</blockquote>
          {c.cited_by.length > 0 ? <p className="mt-1 text-xs">Cited by: {c.cited_by.join(", ")}</p> : <p className="mt-1 text-xs text-muted-foreground">Found by the search but not cited by a possible cause or risk.</p>}
          {c.licensing_note ? <p className="mt-1 text-[11px] text-muted-foreground">Licensing: {c.licensing_note}</p> : null}
        </li>
      ))}
    </ul>
  );
}

/** Screen 18: linked complaints and supporting engineering references. */
export function EvidenceReferences({ members, citations, note }: { members: IncidentMember[]; citations: Citation[]; note: string }) {
  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
      <Card>
        <CardHeader>
          <CardTitle>Linked complaints ({members.length})</CardTitle>
          <CardDescription>Sanitized summaries. Reporter identity and private evidence are not shown.</CardDescription>
        </CardHeader>
        <CardContent>
          {members.length === 0 ? <p className="text-sm text-muted-foreground">No active complaints.</p> : (
            <ul className="space-y-2">
              {members.map((m) => (
                <li key={m.reference} className="rounded-md border p-3 text-sm">
                  <p className="font-mono font-semibold">{m.reference}</p>
                  <p className="text-xs text-muted-foreground">{domainLabel(m.domain)} · {formatDistance(m.distance_from_centroid_m)} from centre · {formatTime(m.received_at)}</p>
                  <p className="mt-1 text-sm">{m.description_excerpt}</p>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Supporting engineering references ({citations.length})</CardTitle>
          <CardDescription>{note}</CardDescription>
        </CardHeader>
        <CardContent><SourceReferences citations={citations} /></CardContent>
      </Card>
    </div>
  );
}
