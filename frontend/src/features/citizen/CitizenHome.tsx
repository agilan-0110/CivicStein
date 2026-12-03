import { ArrowRight, FileText, Map, Mic } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { EmptyState, ErrorState, LoadingScreen, SafetyNotice, SimulatedNotice, UpcomingTag } from "@/components/States";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/features/auth/AuthContext";
import { ReportList } from "@/features/citizen/MyReports";
import { DOMAINS } from "@/features/domains";
import { complaintsService } from "@/services/complaintsService";
import type { ComplaintSummary } from "@/types";
import { errorMessage } from "@/utils/messages";

/** Screen 05 with backlog corrections: no city/zone banner and untruncated category text. */
export function CitizenHome() {
  const { user } = useAuth();
  const [recent, setRecent] = useState<{ items: ComplaintSummary[]; total: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    complaintsService.mine(1, 3).then(setRecent).catch((caught) => setError(errorMessage(caught)));
  }, []);

  return (
    <div className="space-y-8">
      <section>
        <p className="text-sm text-muted-foreground">Welcome, {user?.display_name}</p>
        <h1 className="mt-1 text-3xl font-bold leading-tight sm:text-4xl">Better cities start with you.</h1>
        <p className="mt-2 text-muted-foreground">Report an issue without needing to know which department handles it.</p>
      </section>

      <section className="space-y-4 rounded-lg bg-graphite p-5 text-canvas sm:p-6" aria-labelledby="report-heading">
        <span className="inline-flex items-center gap-2 rounded-full bg-surface px-3 py-1 text-xs font-semibold uppercase tracking-wider text-lime">
          <Mic className="size-3.5" aria-hidden="true" />Voice, photo or text · English or தமிழ்
        </span>
        <h2 id="report-heading" className="text-2xl font-semibold">Report an infrastructure issue</h2>
        <p className="text-sm text-[#A4ADB8]">Describe it, take a live photo from a safe distance and confirm the location. It takes about a minute.</p>
        <Button asChild size="lg" className="w-full"><Link to="/report">Report an issue<ArrowRight /></Link></Button>
      </section>

      <section className="grid grid-cols-2 gap-3">
        <Link to="/citizen/reports" className="space-y-2 rounded-lg border bg-card p-4 hover:border-primary">
          <FileText className="size-5" aria-hidden="true" /><p className="font-semibold">Track a report</p><p className="text-sm text-muted-foreground">Status and updates</p>
        </Link>
        <div aria-disabled="true" className="space-y-2 rounded-lg border bg-card p-4">
          <Map className="size-5" aria-hidden="true" /><p className="font-semibold">Nearby issues</p><p className="text-sm text-muted-foreground">Public infrastructure map</p><UpcomingTag />
        </div>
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
        <div className="flex items-center justify-between">
          <h2 id="reports-heading" className="text-xl font-semibold">Recent reports</h2>
          {recent && recent.total > 0 ? <Link to="/citizen/reports" className="text-sm font-semibold underline-offset-4 hover:underline">View all</Link> : null}
        </div>
        {error ? <ErrorState message={error} /> : !recent ? <LoadingScreen label="Loading your reports" /> : recent.items.length === 0 ? (
          <EmptyState icon={FileText} title="No reports yet">Reports you submit will appear here with their progress.</EmptyState>
        ) : <ReportList items={recent.items} />}
      </section>

      <SafetyNotice />
      <SimulatedNotice className="text-center" />
    </div>
  );
}
