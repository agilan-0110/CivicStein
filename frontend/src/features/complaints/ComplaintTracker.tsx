import { Eye, Loader2, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";

import { InlineAlert } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { complaintsService } from "@/services/complaintsService";
import type { ComplaintDetail } from "@/types";
import { errorMessage } from "@/utils/messages";

import { AI_LABELS, DOMAIN_LABELS, formatTime, STATUS_LABELS } from "./labels";

function EvidenceItem({ complaint, item, guestCredential }: { complaint: ComplaintDetail; item: ComplaintDetail["evidence"][number]; guestCredential?: string }) {
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function load() {
    setBusy(true);
    setError(null);
    try {
      setUrl((await complaintsService.evidenceUrl(complaint.reference, item.id, guestCredential)).url);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }
  return (
    <li className="space-y-2 rounded-md border p-3 text-sm">
      <div className="flex items-center justify-between gap-2">
        <span className="font-medium">{item.kind === "photo" ? "Photo" : "Voice recording"} · {Math.round(item.size_bytes / 1024)} KB</span>
        {item.possible_duplicate ? <Badge tone="warning">Possible duplicate</Badge> : null}
      </div>
      {url ? (item.kind === "photo" ? <img src={url} alt="Report evidence" className="max-h-64 rounded-md" /> : <audio controls src={url} className="w-full" />) : (
        <Button size="sm" variant="outline" onClick={load} disabled={busy}>{busy ? <Loader2 className="animate-spin" /> : <Eye />}View (private link, 5 minutes)</Button>
      )}
      {error ? <InlineAlert>{error}</InlineAlert> : null}
    </li>
  );
}

/** Req 6.6: only the reference of this report's own incident. No staff links, other reports or counts. */
function IncidentLink({ reference }: { reference: string }) {
  return (
    <section aria-labelledby="incident-link" className="rounded-lg border bg-card p-5">
      <h2 id="incident-link" className="text-lg font-semibold">Linked to incident <span className="font-heading">{reference}</span></h2>
      <p className="mt-1 text-sm text-muted-foreground">Your report has been grouped with related reports for coordinated review. Grouping does not confirm a cause.</p>
    </section>
  );
}

/** Screen 11: status timeline, advisory AI notes and private evidence. */
export function ComplaintTracker({ complaint, guestCredential }: { complaint: ComplaintDetail; guestCredential?: string }) {
  const ai = complaint.ai;
  return (
    <div className="space-y-5">
      <div className="rounded-lg border bg-card p-5">
        <p className="text-xs uppercase tracking-wider text-muted-foreground">Reference</p>
        <p className="font-heading text-xl font-bold">{complaint.reference}</p>
        <div className="mt-3 flex flex-wrap gap-2">
          <Badge tone={complaint.status === "awaiting_review" ? "info" : "neutral"}>{STATUS_LABELS[complaint.status] ?? complaint.status}</Badge>
          <Badge>AI review: {AI_LABELS[complaint.ai_status] ?? complaint.ai_status}</Badge>
        </div>
        <p className="mt-3 whitespace-pre-wrap text-sm" lang={complaint.description_language === "ta" ? "ta" : undefined}>{complaint.description || "(voice description)"}</p>
        <p className="mt-2 text-xs text-muted-foreground">Received {formatTime(complaint.received_at)}{complaint.landmark ? ` · ${complaint.landmark}` : ""}</p>
        {complaint.safety_exception_reason ? <p className="mt-1 text-xs text-muted-foreground">Safety exception: {complaint.safety_exception_reason}</p> : null}
      </div>

      {complaint.incident_reference ? <IncidentLink reference={complaint.incident_reference} /> : null}

      <section aria-labelledby="timeline" className="space-y-2">
        <h2 id="timeline" className="text-lg font-semibold">Progress</h2>
        <ol className="space-y-3 border-l-2 border-border pl-4">
          {complaint.history.map((entry, index) => (
            <li key={index} className="relative">
              <span className="absolute -left-[1.4rem] top-1 size-3 rounded-full bg-primary ring-2 ring-background" aria-hidden="true" />
              <p className="text-sm font-semibold">{STATUS_LABELS[entry.to_status] ?? entry.to_status}</p>
              <p className="text-xs text-muted-foreground">{formatTime(entry.created_at)}{entry.note ? ` · ${entry.note}` : ""}</p>
            </li>
          ))}
        </ol>
      </section>

      <section aria-labelledby="ai" className="space-y-3 rounded-lg border bg-card p-5">
        <h2 id="ai" className="flex items-center gap-2 text-lg font-semibold"><Sparkles className="size-4" />Preliminary AI notes</h2>
        <p className="text-xs text-muted-foreground">Advisory only. These are machine suggestions, not verified findings. Authorized staff decide routing and causes after review.</p>
        {complaint.preliminary_categories.length ? (
          <ul className="flex flex-wrap gap-2">
            {complaint.preliminary_categories.map((c) => <li key={c.domain}><Badge tone="neutral">{DOMAIN_LABELS[c.domain] ?? c.domain} · {Math.round(c.confidence * 100)}%</Badge></li>)}
          </ul>
        ) : <p className="text-sm text-muted-foreground">{complaint.status === "awaiting_review" ? "No category suggested. Staff will categorise this report." : "Not available yet."}</p>}
        {ai.transcript ? (
          <div className="text-sm"><p className="font-semibold">Voice transcript ({ai.transcript.language})</p>
            <p lang={ai.transcript.language === "ta" ? "ta" : undefined} className="text-muted-foreground">{ai.transcript.original_text}</p>
            {ai.transcript.english_text ? <p className="mt-1 text-muted-foreground">English: {ai.transcript.english_text}</p> : null}</div>
        ) : null}
        {ai.vision ? (
          <div className="text-sm"><p className="font-semibold">Photo notes</p><p className="text-muted-foreground">{ai.vision.description}</p>
            <p className="text-xs text-muted-foreground">Text and photo: {ai.vision.consistency}{ai.vision.hazards.length ? ` · Possible visible hazards: ${ai.vision.hazards.join(", ")}` : ""}</p></div>
        ) : null}
      </section>

      {complaint.evidence.length ? (
        <section aria-labelledby="evidence" className="space-y-2">
          <h2 id="evidence" className="text-lg font-semibold">Your evidence</h2>
          <ul className="space-y-2">{complaint.evidence.map((item) => <EvidenceItem key={item.id} complaint={complaint} item={item} guestCredential={guestCredential} />)}</ul>
        </section>
      ) : null}
    </div>
  );
}

/** Loads a complaint and refreshes while advisory processing is still running. */
export function useComplaint(reference: string | null, guestCredential?: string) {
  const [complaint, setComplaint] = useState<ComplaintDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    if (!reference) return;
    let active = true;
    let timer: number | undefined;
    let polls = 0;
    async function load() {
      setLoading(true);
      try {
        const next = await complaintsService.get(reference as string, guestCredential);
        if (!active) return;
        setComplaint(next);
        setError(null);
        if (next.status !== "awaiting_review" && polls++ < 24) timer = window.setTimeout(load, 5000);
      } catch (caught) {
        if (active) setError(errorMessage(caught));
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [reference, guestCredential]);
  return { complaint, error, loading };
}
