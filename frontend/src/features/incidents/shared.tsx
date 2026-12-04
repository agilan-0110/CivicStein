import { Info, Loader2 } from "lucide-react";
import { useId, useState, type FormEvent, type ReactNode } from "react";
import { useLocation } from "react-router-dom";

import { InlineAlert } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { DOMAIN_LABELS } from "@/features/complaints/labels";
import { cn } from "@/lib/utils";
import { ApiError } from "@/services/apiClient";
import { validateReason } from "@/services/incidentsService";
import { MAX_REASON_LENGTH, type CandidateStatus, type Role } from "@/types";
import { errorMessage } from "@/utils/messages";

/** Console root for the current route, so the same screens serve /official and /admin. */
export function useConsoleBase(): string {
  const { pathname } = useLocation();
  return pathname.startsWith("/admin") ? "/admin" : "/official";
}

export const CANDIDATE_STATUS: Record<CandidateStatus, { label: string; tone: "neutral" | "info" | "success" | "warning" | "critical" }> = {
  proposed: { label: "Awaiting decision", tone: "warning" },
  auto_approved: { label: "Auto-grouped", tone: "info" },
  approved: { label: "Approved", tone: "success" },
  rejected: { label: "Rejected", tone: "critical" },
  not_eligible: { label: "Not eligible", tone: "neutral" },
};

export const canManageIncidents = (role: Role | undefined) => role === "supervisor" || role === "admin";

export const domainLabel = (code: string | null | undefined) => (code ? DOMAIN_LABELS[code] ?? code : "Unclassified");

export function formatDistance(metres: number | null | undefined): string {
  if (metres === null || metres === undefined) return "Unknown";
  return metres >= 1000 ? `${(metres / 1000).toFixed(1)} km` : `${Math.round(metres)} m`;
}

export const formatPercent = (value: number | null | undefined) =>
  value === null || value === undefined ? "—" : `${Math.round(value * 100)}`;

/** Clear messages for workflow errors; everything else uses the server message. */
export function workflowErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 403) {
      return `Not permitted: cross-category decisions, merges, splits and reprocessing need a supervisor of an involved department or an administrator. (${error.message})`;
    }
    if (error.status === 409) {
      return `Conflict: ${error.message} Reload to see the current state.`;
    }
    if (error.status === 404) return "Not found in your department scope. It may have been merged or removed.";
  }
  return errorMessage(error);
}

/** Always-visible statement that grouping is organisational only (Requirement 4.5). */
export function GroupingNote({ text, className }: { text?: string; className?: string }) {
  return (
    <div role="note" className={cn("flex gap-3 rounded-lg border border-info/40 bg-info/10 p-4 text-sm", className)}>
      <Info className="mt-0.5 size-4 shrink-0 text-info" aria-hidden="true" />
      <p>
        {text ?? "Grouping organises related reports. It does not confirm an underlying cause or authorize a repair plan; field inspection confirms causes."}
      </p>
    </div>
  );
}

/** Collapsed section for numerical scores, identifiers and engineering terms behind a plain-language summary. */
export function TechnicalDetails({ children, label = "Technical details", className }: { children: ReactNode; label?: string; className?: string }) {
  return (
    <details className={cn("group rounded-md border border-dashed px-3 py-2 text-xs", className)}>
      <summary className="cursor-pointer select-none font-semibold text-muted-foreground hover:text-foreground">{label}</summary>
      <div className="mt-2 space-y-2">{children}</div>
    </details>
  );
}

/** Required reason textarea with client validation that mirrors the server rule. */
export function ReasonField({ value, onChange, error, label = "Reason", hint }: {
  value: string;
  onChange: (value: string) => void;
  error: string | null;
  label?: string;
  hint?: string;
}) {
  const id = useId();
  const errorId = `${id}-error`;
  const hintId = `${id}-hint`;
  return (
    <div className="space-y-2">
      <div className="flex items-baseline justify-between gap-2">
        <Label htmlFor={id}>{label}</Label>
        <span className="text-xs text-muted-foreground">Required · {value.trim().length}/{MAX_REASON_LENGTH}</span>
      </div>
      <textarea
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        rows={4}
        aria-required="true"
        aria-invalid={error ? "true" : undefined}
        aria-describedby={[hint ? hintId : null, error ? errorId : null].filter(Boolean).join(" ") || undefined}
        className="flex w-full rounded-md border border-input bg-card px-3 py-2 text-base text-foreground placeholder:text-muted-foreground aria-[invalid=true]:border-critical sm:text-sm"
      />
      {hint ? <p id={hintId} className="text-xs text-muted-foreground">{hint}</p> : null}
      {error ? <p id={errorId} className="text-sm text-critical">{error}</p> : null}
    </div>
  );
}

/**
 * Dialog that blocks submission until a valid reason exists. `onSubmit` may
 * throw; the error is shown in the dialog and the dialog stays open.
 */
export function ReasonDialog({ open, onOpenChange, title, description, submitLabel, onSubmit, children, extraValid = true, destructive }: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  submitLabel: string;
  onSubmit: (reason: string) => Promise<void>;
  children?: ReactNode;
  extraValid?: boolean;
  destructive?: boolean;
}) {
  const [reason, setReason] = useState("");
  const [reasonError, setReasonError] = useState<string | null>(null);
  const [serverError, setServerError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function change(value: boolean) {
    if (!value) {
      setReason("");
      setReasonError(null);
      setServerError(null);
    }
    onOpenChange(value);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problem = validateReason(reason);
    setReasonError(problem);
    if (problem || !extraValid) return;
    setBusy(true);
    setServerError(null);
    try {
      await onSubmit(reason.trim());
      change(false);
    } catch (caught) {
      setServerError(workflowErrorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={change}>
      <DialogContent title={title} description={description}>
        <form className="space-y-4" onSubmit={submit} noValidate>
          {children}
          <ReasonField value={reason} onChange={setReason} error={reasonError} hint="Recorded with your name and time in the audit log." />
          {serverError ? <InlineAlert>{serverError}</InlineAlert> : null}
          <Button type="submit" className="w-full" variant={destructive ? "destructive" : "default"} disabled={busy || !extraValid}>
            {busy ? <Loader2 className="animate-spin" /> : null}{submitLabel}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function Pagination({ page, pageSize, total, noun, onPage }: {
  page: number;
  pageSize: number;
  total: number;
  noun: string;
  onPage: (page: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (total === 0) return null;
  return (
    <nav aria-label={`${noun} pages`} className="flex items-center justify-between text-sm text-muted-foreground">
      <span>{total} {noun}{total === 1 ? "" : "s"} · page {page} of {pages}</span>
      <div className="flex gap-2">
        <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</Button>
        <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</Button>
      </div>
    </nav>
  );
}
