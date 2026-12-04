import {
  ArrowRight, Check, Clock, Copy, Droplets, FlaskConical, KeyRound, Lock, ShieldCheck, TrafficCone, UserRound, type LucideIcon,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { PORTALS } from "@/features/auth/routeGuard";
import type { Portal } from "@/types";

/** Featured synthetic incident for the guided evaluation (public, sanitized view on the map). */
export const FEATURED_INCIDENT = "INC-2026-5V6EKXAV";

interface DemoRole {
  key: string;
  title: string;
  email: string;
  portal: Portal;
  icon: LucideIcon;
  description: string;
}

/** Judge accounts. Emails only: passwords are shared privately with judges and never shipped in the frontend. */
export const DEMO_ROLES: DemoRole[] = [
  {
    key: "citizen", title: "Citizen", email: "judge.citizen@example.com", portal: "citizen", icon: UserRound,
    description: "Report an issue with a live photo, voice and GPS, then follow your reports and the citizen map.",
  },
  {
    key: "roads", title: "Roads Official", email: "judge.roads@example.com", portal: "department", icon: TrafficCone,
    description: "Roads department queue: open assigned tasks, add live repair evidence and submit work for verification.",
  },
  {
    key: "water", title: "Water Supply Official", email: "judge.water@example.com", portal: "department", icon: Droplets,
    description: "Water Supply department view of incidents involving water mains, with assigned inspection and repair tasks.",
  },
  {
    key: "supervisor", title: "Roads Supervisor", email: "judge.supervisor@example.com", portal: "department", icon: ShieldCheck,
    description: "Review correlation proposals, read the Incident Analysis and graph, approve repair plans and verify work.",
  },
  {
    key: "admin", title: "Administrator", email: "judge.admin@example.com", portal: "admin", icon: KeyRound,
    description: "Operational dashboards plus synthetic user and department management. Every privileged action is audited.",
  },
];

const PORTAL_LABEL: Record<Portal, string> = { citizen: "Citizen portal", department: "Department portal", admin: "Admin portal" };

function CopyEmail({ email }: { email: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const timer = useRef<number>();
  useEffect(() => () => window.clearTimeout(timer.current), []);
  async function copy() {
    try {
      await navigator.clipboard.writeText(email);
      setState("copied");
    } catch {
      setState("failed");
    }
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setState("idle"), 2500);
  }
  return (
    <>
      <Button type="button" variant="outline" size="sm" onClick={copy} aria-label={`Copy email ${email}`}>
        {state === "copied" ? <Check /> : <Copy />}{state === "copied" ? "Copied" : "Copy email"}
      </Button>
      <span role="status" aria-live="polite" className="sr-only">
        {state === "copied" ? `${email} copied` : state === "failed" ? "Copy failed. Select the email and copy it manually." : ""}
      </span>
      {state === "failed" ? <span className="text-xs text-muted-foreground">Copy failed. Select the email above.</span> : null}
    </>
  );
}

function RoleCard({ role }: { role: DemoRole }) {
  const navigate = useNavigate();
  const Icon = role.icon;
  return (
    <li className="flex flex-col gap-4 rounded-lg border bg-card p-5">
      <div className="flex items-start gap-3">
        <span className="flex size-11 shrink-0 items-center justify-center rounded-md bg-graphite text-lime" aria-hidden="true">
          <Icon className="size-5" />
        </span>
        <div className="min-w-0">
          <h2 className="text-lg font-semibold leading-tight">{role.title}</h2>
          <Badge className="mt-1">{PORTAL_LABEL[role.portal]}</Badge>
        </div>
      </div>
      <p className="flex-1 text-sm text-muted-foreground">{role.description}</p>
      <div className="space-y-2">
        <p className="break-all rounded-md border bg-muted/40 px-3 py-2 font-mono text-sm" aria-label={`${role.title} email`}>{role.email}</p>
        <div className="flex flex-wrap items-center gap-2">
          <CopyEmail email={role.email} />
          <Button type="button" size="sm" onClick={() => navigate(PORTALS[role.portal].loginPath, { state: { email: role.email } })}
            aria-label={`Open ${PORTAL_LABEL[role.portal]} as ${role.title}`}>
            Open portal<ArrowRight />
          </Button>
        </div>
      </div>
    </li>
  );
}

const SEQUENCE: { who: string; what: string }[] = [
  { who: "Citizen", what: "Report an issue with the in-app camera, voice and location, then track it and open the citizen map." },
  { who: "Roads Supervisor", what: `Open Correlations to review a proposal, then incident ${FEATURED_INCIDENT} and its Incident Analysis: possible causes, connection graph and engineering references.` },
  { who: "Roads Supervisor", what: "Open the Repair Plan tab to see coordinated department tasks and what must be completed first." },
  { who: "Roads or Water Supply Official", what: "Open an assigned task, add live photo evidence and submit it for verification." },
  { who: "Roads Supervisor", what: "Verify the submitted task and check the Closure tab: every gate is enforced on the server." },
  { who: "Administrator", what: "Review the dashboards, users and departments; then see sanitized progress on the public map." },
];

/** /demo: public guide for hackathon judges. It shows emails only; it never signs anyone in. */
export function DemoAccessPage() {
  return (
    <div className="container space-y-8 py-8 sm:py-12">
      <section className="max-w-3xl space-y-3">
        <p className="text-xs font-semibold uppercase tracking-[0.2em] text-muted-foreground">Hackathon judging · Prototype sandbox</p>
        <h1 className="text-3xl font-bold sm:text-4xl">Demo Access</h1>
        <p className="text-muted-foreground">
          Explore CivicStein with five synthetic judge accounts. Choose a role, copy its email and open the matching portal; the
          email is filled in for you.
        </p>
      </section>

      <section aria-label="Before you start" className="grid gap-3 md:grid-cols-3">
        <div className="flex gap-3 rounded-lg border border-lime/40 bg-lime/10 p-4 text-sm">
          <Lock className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <p><strong>Passwords</strong> are provided in the private hackathon judging instructions. They are never shown on this page or stored in the app.</p>
        </div>
        <div className="flex gap-3 rounded-lg border p-4 text-sm">
          <FlaskConical className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <p><strong>Synthetic data only.</strong> Reports, photos, incidents and repairs are simulated. CivicStein is not an official government or emergency service.</p>
        </div>
        <div className="flex gap-3 rounded-lg border p-4 text-sm">
          <Clock className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <p><strong>Free-tier hosting.</strong> The API sleeps when idle, so the first sign-in after a pause can take about a minute. Later requests are fast.</p>
        </div>
      </section>

      <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3" aria-label="Demo roles">
        {DEMO_ROLES.map((role) => <RoleCard key={role.key} role={role} />)}
      </ul>

      <section aria-labelledby="sequence-heading" className="space-y-3 rounded-lg border bg-card p-5 sm:p-6">
        <h2 id="sequence-heading" className="text-xl font-semibold">Recommended evaluation sequence</h2>
        <ol className="space-y-2">
          {SEQUENCE.map((s, i) => (
            <li key={s.what} className="flex gap-3 text-sm">
              <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-graphite text-xs font-semibold text-lime">{i + 1}</span>
              <span><span className="font-semibold">{s.who}:</span> {s.what}</span>
            </li>
          ))}
        </ol>
        <p className="text-sm text-muted-foreground">
          No sign-in needed for the public view of the featured incident:{" "}
          <Link to={`/map/${FEATURED_INCIDENT}`} className="font-semibold text-foreground underline underline-offset-4">{FEATURED_INCIDENT} on the public map</Link>.
          AI suggestions are advisory; staff make every decision.
        </p>
      </section>
    </div>
  );
}
