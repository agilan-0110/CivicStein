import { ExternalLink, FileText } from "lucide-react";

import { EmptyState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { formatTime } from "@/features/complaints/labels";
import { domainLabel, formatDistance } from "@/features/incidents/shared";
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

/** Screen 19: root cause hypotheses (unverified). */
export function HypothesesView({ items }: { items: Hypothesis[] }) {
  if (items.length === 0) {
    return <EmptyState title="No hypotheses in this result">The model abstained, was unavailable, or no hypothesis had a valid source or graph reference.</EmptyState>;
  }
  return (
    <div className="space-y-4">
      {items.map((h) => (
        <Card key={h.index}>
          <CardHeader>
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone="warning">{h.badge}</Badge>
              <Badge tone={STRENGTH_TONE[h.evidence_strength] ?? "neutral"}>{h.evidence_strength} evidence</Badge>
            </div>
            <CardTitle className="mt-2">Hypothesis {h.index}: {h.title}</CardTitle>
            <CardDescription>{h.mechanism}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <RefChips label="Observations" refs={h.observation_refs} />
            <RefChips label="Knowledge graph edges" refs={h.edge_refs} />
            <RefChips label="Engineering sources" refs={h.citation_refs} />
            <List title="Contradicting evidence" items={h.contradicting_evidence} />
            <List title="Missing evidence" items={h.missing_evidence} />
            <List title="Recommended inspections" items={h.recommended_inspections} />
          </CardContent>
        </Card>
      ))}
      <p className="text-xs text-muted-foreground">Evidence strength is a qualitative count of supporting observations, sources and verified graph edges, not a probability.</p>
    </div>
  );
}

/** Screen 20 (part 1): conditional risks. */
export function RisksList({ items }: { items: Risk[] }) {
  if (items.length === 0) return <EmptyState title="No conditional risks">No forward graph path from the reported problem reached a consequence node.</EmptyState>;
  return (
    <ul className="space-y-3">
      {items.map((r) => (
        <li key={r.candidate_ref} className="rounded-lg border p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="font-semibold">{r.candidate_ref}: {r.consequence}</p>
            <div className="flex flex-wrap gap-1">
              <Badge tone={SEVERITY_TONE[r.severity]}>Severity {r.severity}</Badge>
              <Badge>Uncertainty {r.uncertainty}</Badge>
              {!r.selected_by_model ? <Badge>Template wording</Badge> : null}
            </div>
          </div>
          <p className="mt-2 text-sm">{r.summary}</p>
          {r.triggering_conditions.length > 0 ? <p className="mt-1 text-xs text-muted-foreground">Conditions: {r.triggering_conditions.join("; ")}</p> : null}
          {r.recommended_action ? <p className="mt-1 text-sm"><span className="font-semibold">Recommended action:</span> {r.recommended_action}</p> : null}
          {r.uncertainty_note ? <p className="mt-1 text-xs text-muted-foreground">{r.uncertainty_note}</p> : null}
          <p className="mt-2 text-[11px] text-muted-foreground">Graph path edges: {r.edge_ids.join(" → ") || "none"} · {RISK_LABEL}</p>
          <RefChips label="Sources" refs={r.citation_refs} />
        </li>
      ))}
    </ul>
  );
}

/** Screen 20 (part 2): heuristic priority breakdown. */
export function PriorityBreakdown({ priority }: { priority: PriorityDetail | null }) {
  if (!priority) return <EmptyState title="No priority yet">Priority is computed when an analysis finishes.</EmptyState>;
  return (
    <div className="space-y-3">
      <SafetyOverrideBanner message={priority.override?.message} />
      <div className="flex flex-wrap items-center gap-2">
        <BandBadge band={priority.band} score={priority.score} />
        {priority.override && priority.computed_band !== priority.band ? (
          <span className="text-xs text-muted-foreground">Weighted score alone gives {priority.computed_band}</span>
        ) : null}
      </div>
      <p className="text-xs text-muted-foreground">{PRIORITY_LABEL}. Rules {priority.rules_version}.</p>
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
      {priority.missing_signals.length > 0 ? (
        <p className="text-xs text-muted-foreground">
          Missing signals: {priority.missing_signals.map((m) => COMPONENT_LABELS[m] ?? m).join(", ")}. Missing optional signals are excluded from the weighted score, not counted as zero.
        </p>
      ) : null}
    </div>
  );
}

const pages = (c: Citation) => (c.page_start === null ? null : c.page_end && c.page_end !== c.page_start ? `pp. ${c.page_start}–${c.page_end}` : `p. ${c.page_start}`);

/** Screen 18: linked complaints and cited engineering sources. */
export function EvidenceReferences({ members, citations, note }: { members: IncidentMember[]; citations: Citation[]; note: string }) {
  return (
    <div className="grid gap-6 xl:grid-cols-2">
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
          <CardTitle>Engineering sources ({citations.length})</CardTitle>
          <CardDescription>{note}</CardDescription>
        </CardHeader>
        <CardContent>
          {citations.length === 0 ? <EmptyState icon={FileText} title="No source excerpts">No sufficiently relevant engineering source was retrieved for this result.</EmptyState> : (
            <ul className="space-y-3">
              {citations.map((c) => (
                <li key={c.citation_id} className="rounded-md border p-3 text-sm">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <p className="font-semibold">{c.citation_id} · {c.title ?? c.source_id}</p>
                    {c.url ? <a className="inline-flex items-center gap-1 text-xs underline" href={c.url} target="_blank" rel="noreferrer noopener">Source<ExternalLink className="size-3" aria-hidden="true" /></a> : null}
                  </div>
                  <p className="text-xs text-muted-foreground">{[c.publisher, c.section_path, pages(c)].filter(Boolean).join(" · ")}</p>
                  <blockquote className="mt-2 border-l-2 border-lime pl-3 text-sm italic">“{c.excerpt}”</blockquote>
                  {c.cited_by.length > 0 ? <p className="mt-1 text-xs">Cited by: {c.cited_by.join(", ")}</p> : <p className="mt-1 text-xs text-muted-foreground">Retrieved but not cited by a hypothesis or risk.</p>}
                  {c.licensing_note ? <p className="mt-1 text-[11px] text-muted-foreground">Licensing: {c.licensing_note}</p> : null}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
