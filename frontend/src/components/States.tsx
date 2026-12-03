import { AlertTriangle, Info, Loader2, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export function LoadingScreen({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex min-h-[40vh] items-center justify-center gap-3 text-muted-foreground" role="status" aria-live="polite">
      <Loader2 className="size-5 animate-spin" aria-hidden="true" />
      <span>{label}…</span>
    </div>
  );
}

export function EmptyState({ icon: Icon = Info, title, children, action }: {
  icon?: LucideIcon;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed px-6 py-10 text-center">
      <Icon className="size-8 text-muted-foreground" aria-hidden="true" />
      <h3 className="text-base font-semibold">{title}</h3>
      {children ? <p className="max-w-md text-sm text-muted-foreground">{children}</p> : null}
      {action}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-start gap-3 rounded-lg border border-critical/40 bg-critical/10 p-4 text-sm">
      <p className="flex items-center gap-2 font-medium"><AlertTriangle className="size-4 text-critical" aria-hidden="true" />{message}</p>
      {onRetry ? <Button size="sm" variant="outline" onClick={onRetry}>Try again</Button> : null}
    </div>
  );
}

export function InlineAlert({ tone = "critical", children, className }: { tone?: "critical" | "info" | "success"; children: ReactNode; className?: string }) {
  const tones = {
    critical: "border-critical/40 bg-critical/10",
    info: "border-info/40 bg-info/10",
    success: "border-success/40 bg-success/10",
  };
  return <div role={tone === "critical" ? "alert" : "status"} className={cn("rounded-md border px-3 py-2 text-sm", tones[tone], className)}>{children}</div>;
}

/** Hazard guidance shown wherever reporting is offered. */
export function SafetyNotice() {
  return (
    <div className="flex gap-3 rounded-lg border border-warning/40 bg-warning/10 p-4 text-sm">
      <AlertTriangle className="mt-0.5 size-5 shrink-0 text-warning" aria-hidden="true" />
      <p>
        <strong>Stay safe.</strong> Keep away from fallen wires, open manholes, flooding or exposed electrical equipment.
        For immediate danger contact emergency services (112) or your electricity or water utility. Do not wait for this app.
      </p>
    </div>
  );
}

export function SimulatedNotice({ className }: { className?: string }) {
  return (
    <p className={cn("text-xs text-muted-foreground", className)}>
      CivicStein is a prototype simulation of a municipal workflow. It is not an official government or emergency service.
    </p>
  );
}

export function UpcomingTag() {
  return <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Later release</span>;
}