import { AlertTriangle, MapPinned } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { EmptyState, ErrorState, LoadingScreen } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { DOMAINS } from "@/features/domains";
import { domainLabel } from "@/features/incidents/shared";
import { PUBLIC_STATUS } from "@/features/tasks/labels";
import { publicService } from "@/services/tasksService";
import type { PublicIncident, PublicIncidentList, PublicStatus } from "@/types/tasks";
import { errorMessage } from "@/utils/messages";

const IncidentMap = lazy(() => import("./IncidentMap"));

export function IncidentCard({ incident, active, onSelect, basePath = "/map" }: { incident: PublicIncident; active?: boolean; onSelect?: () => void; basePath?: string }) {
  const status = PUBLIC_STATUS[incident.public_status];
  return (
    <li className={`rounded-lg border p-3 ${active ? "border-primary" : ""}`}>
      <button type="button" className="w-full text-left" onClick={onSelect} aria-pressed={active}>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={status.tone}>{status.label}</Badge>
          <span className="text-sm font-semibold">{domainLabel(incident.primary_domain)}</span>
        </div>
        {incident.domains.length > 1 ? (
          <p className="text-xs text-muted-foreground">
            Also involves {incident.domains.filter((d) => d !== incident.primary_domain).map(domainLabel).join(", ")}
          </p>
        ) : null}
        <p className="mt-1 font-mono text-xs text-muted-foreground">{incident.reference}</p>
        <p className="text-xs text-muted-foreground">
          {incident.report_count} report{incident.report_count === 1 ? "" : "s"} · opened {new Date(incident.opened_at).toLocaleDateString()}
        </p>
        {incident.public_notice ? (
          <p className="mt-2 flex gap-1 text-xs text-critical"><AlertTriangle className="size-3 shrink-0" aria-hidden="true" />{incident.public_notice}</p>
        ) : null}
      </button>
      {active ? <Button asChild size="sm" variant="outline" className="mt-2"><Link to={`${basePath}/${incident.reference}`}>View progress</Link></Button> : null}
    </li>
  );
}

/**
 * Sanitized public incident map. `variant="citizen"` renders it inside the citizen shell (single column,
 * detail links stay under /citizen/map); the data, rounding and privacy rules are identical.
 */
export function PublicMap({ variant = "public" }: { variant?: "public" | "citizen" }) {
  const citizen = variant === "citizen";
  const basePath = citizen ? "/citizen/map" : "/map";
  const [domain, setDomain] = useState("");
  const [status, setStatus] = useState<PublicStatus | "">("");
  const [data, setData] = useState<PublicIncidentList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setData(await publicService.incidents({ domain, status }));
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }, [domain, status]);
  useEffect(() => { void load(); }, [load]);

  return (
    <div className={citizen ? "space-y-4" : "container space-y-4 py-6"}>
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold"><MapPinned className="size-6" aria-hidden="true" />Public infrastructure map</h1>
        <p className="text-sm text-muted-foreground">{data?.disclaimer ?? "Simulated workflow for demonstration. Locations are approximate."}</p>
      </div>
      <div className="flex flex-wrap items-end gap-4">
        <div className="space-y-1">
          <Label htmlFor="map-domain">Department</Label>
          <select id="map-domain" value={domain} onChange={(e) => setDomain(e.target.value)} className="h-9 rounded-md border border-input bg-card px-2 text-sm">
            <option value="">All departments</option>
            {DOMAINS.map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
          </select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="map-status">Status</Label>
          <select id="map-status" value={status} onChange={(e) => setStatus(e.target.value as PublicStatus | "")} className="h-9 rounded-md border border-input bg-card px-2 text-sm">
            <option value="">All statuses</option>
            {Object.entries(PUBLIC_STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
        </div>
      </div>
      {error ? <ErrorState message={error} onRetry={load} /> : !data ? <LoadingScreen label="Loading map" /> : (
        <div className={citizen ? "grid gap-4" : "grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]"}>
          <Card className="h-[55vh] min-h-[320px] overflow-hidden lg:h-[70vh]">
            <Suspense fallback={<LoadingScreen label="Loading map" />}>
              <IncidentMap incidents={data.items} selected={selected} onSelect={setSelected} />
            </Suspense>
          </Card>
          <Card>
            <CardContent className="max-h-[70vh] overflow-y-auto pt-6">
              {data.items.length === 0 ? (
                <EmptyState title="No incidents to show">No incidents match these filters.</EmptyState>
              ) : (
                <ul className="space-y-2" aria-label="Incidents">
                  {data.items.map((i) => (
                    <IncidentCard key={i.reference} incident={i} basePath={basePath} active={selected === i.reference} onSelect={() => setSelected(i.reference)} />
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>
      )}
      <p className="text-xs text-muted-foreground">
        Report a hazard you can see from a safe place. In an emergency, keep away and contact emergency or utility services.{" "}
        <Link to="/report" className="underline">Report an issue</Link>
      </p>
    </div>
  );
}
