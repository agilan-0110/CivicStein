import { ArrowRight, FileText, Map, Mic } from "lucide-react";

import { EmptyState, SafetyNotice, SimulatedNotice, UpcomingTag } from "@/components/States";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/features/auth/AuthContext";
import { DOMAINS } from "@/features/domains";

/** Screen 05 with backlog corrections: no city/zone banner and untruncated category text. */
export function CitizenHome() {
  const { user } = useAuth();
  return (
    <div className="space-y-8">
      <section>
        <p className="text-sm text-muted-foreground">Welcome, {user?.display_name}</p>
        <h1 className="mt-1 text-3xl font-bold leading-tight sm:text-4xl">Better cities start with you.</h1>
        <p className="mt-2 text-muted-foreground">Report an issue without needing to know which department handles it.</p>
      </section>

      <section className="space-y-4 rounded-lg bg-graphite p-5 text-canvas sm:p-6" aria-labelledby="report-heading">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="inline-flex items-center gap-2 rounded-full bg-surface px-3 py-1 text-xs font-semibold uppercase tracking-wider text-lime">
            <Mic className="size-3.5" aria-hidden="true" />Voice, photo or text
          </span>
          <span className="rounded-full bg-surface px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-[#A4ADB8]">Later release</span>
        </div>
        <h2 id="report-heading" className="text-2xl font-semibold">Report an infrastructure issue</h2>
        <p className="text-sm text-[#A4ADB8]">
          Reporting with live photo, location and voice in English or Tamil arrives in the next release. Your account is ready for it.
        </p>
        <Button size="lg" className="w-full" disabled>Report an issue<ArrowRight /></Button>
      </section>

      <section className="grid grid-cols-2 gap-3">
        {[{ icon: FileText, title: "Track a report", text: "Status and updates" }, { icon: Map, title: "Nearby issues", text: "Public infrastructure map" }].map(
          ({ icon: Icon, title, text }) => (
            <div key={title} aria-disabled="true" className="space-y-2 rounded-lg border bg-card p-4">
              <Icon className="size-5" aria-hidden="true" />
              <p className="font-semibold">{title}</p>
              <p className="text-sm text-muted-foreground">{text}</p>
              <UpcomingTag />
            </div>
          ),
        )}
      </section>

      <section aria-labelledby="categories-heading" className="space-y-3">
        <h2 id="categories-heading" className="text-xl font-semibold">Infrastructure categories</h2>
        <p className="text-sm text-muted-foreground">CivicStein routes your report; you never need to choose a department.</p>
        <ul className="grid gap-3 sm:grid-cols-2">
          {DOMAINS.map(({ code, name, description, icon: Icon }) => (
            <li key={code} className="flex gap-3 rounded-lg border bg-card p-4">
              <span className="flex size-11 shrink-0 items-center justify-center rounded-md bg-muted"><Icon className="size-5" aria-hidden="true" /></span>
              <span><span className="block font-semibold">{name}</span><span className="block text-sm text-muted-foreground">{description}</span></span>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="reports-heading" className="space-y-3">
        <h2 id="reports-heading" className="text-xl font-semibold">My reports</h2>
        <EmptyState icon={FileText} title="No reports yet">
          Reports you submit will appear here with their progress. Reporting opens in the next release.
        </EmptyState>
      </section>

      <SafetyNotice />
      <SimulatedNotice className="text-center" />
    </div>
  );
}