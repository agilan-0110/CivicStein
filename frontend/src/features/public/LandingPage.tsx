import { ArrowRight, GitBranch, Network, SearchCheck, ShieldCheck, Wrench, type LucideIcon } from "lucide-react";
import { Link } from "react-router-dom";

import { SafetyNotice, UpcomingTag } from "@/components/States";
import { Button } from "@/components/ui/button";
import { DOMAINS } from "@/features/domains";

const PIPELINE: { title: string; text: string; icon: LucideIcon }[] = [
  { title: "Citizen reports", text: "Photo, voice or text in English or Tamil, with live location and capture time.", icon: SearchCheck },
  { title: "Connected failures", text: "Nearby reports are grouped by place, time, meaning and infrastructure dependencies.", icon: Network },
  { title: "Grounded investigation", text: "Possible causes and risks are explained with cited engineering sources and graph paths.", icon: GitBranch },
  { title: "Human approval", text: "Authorized officials approve complex groupings and cross-department repair plans.", icon: ShieldCheck },
  { title: "Coordinated repair", text: "Department tasks with dependencies, field evidence and verified closure.", icon: Wrench },
];

/** Screens 01 (desktop) and 02 (mobile) as one responsive route. */
export function LandingPage() {
  return (
    <>
      <section className="border-b">
        <div className="container grid gap-10 py-14 md:py-20 lg:grid-cols-[1.2fr_1fr] lg:items-center">
          <div className="space-y-6">
            <p className="text-xs font-semibold uppercase tracking-[0.2em] text-muted-foreground">Urban infrastructure intelligence · Prototype</p>
            <h1 className="text-4xl font-bold leading-[1.05] sm:text-5xl lg:text-6xl">
              Connecting failures.<br /><span className="text-primary">Reviving cities.</span>
            </h1>
            <p className="max-w-xl text-lg text-muted-foreground">
              CivicStein turns separate citizen observations into connected infrastructure investigations, so departments
              can find root causes, anticipate cascading risks and coordinate evidence-based repairs.
            </p>
            <div className="flex flex-col gap-3 sm:flex-row">
              <Button asChild size="lg"><Link to="/register">Create a citizen account<ArrowRight /></Link></Button>
              <Button asChild size="lg" variant="outline"><Link to="/login">Sign in</Link></Button>
            </div>
            <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
              Guest reporting without an account <UpcomingTag />
            </p>
          </div>
          <div className="rounded-lg border bg-card p-6">
            <h2 className="text-lg font-semibold">Five infrastructure domains</h2>
            <ul className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-1">
              {DOMAINS.map(({ code, name, description, icon: Icon }) => (
                <li key={code} className="flex gap-3 rounded-md border p-3">
                  <span className="flex size-10 shrink-0 items-center justify-center rounded-md bg-muted"><Icon className="size-5" aria-hidden="true" /></span>
                  <span><span className="block font-semibold">{name}</span><span className="text-sm text-muted-foreground">{description}</span></span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      <section className="container py-14">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <h2 className="text-2xl font-bold sm:text-3xl">How CivicStein is designed to work</h2>
          <p className="text-sm text-muted-foreground">Capabilities arrive incrementally; sign-in and accounts are live today.</p>
        </div>
        <ol className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {PIPELINE.map(({ title, text, icon: Icon }, index) => (
            <li key={title} className="rounded-lg border bg-card p-5">
              <div className="flex items-center justify-between">
                <Icon className="size-6 text-foreground" aria-hidden="true" />
                <span className="font-heading text-sm text-muted-foreground">0{index + 1}</span>
              </div>
              <h3 className="mt-4 font-semibold">{title}</h3>
              <p className="mt-2 text-sm text-muted-foreground">{text}</p>
            </li>
          ))}
        </ol>
        <p className="mt-6 max-w-3xl text-sm text-muted-foreground">
          AI suggestions are hypotheses, not confirmed causes. Field inspection by authorized staff confirms causes,
          and repairs close only after verified evidence.
        </p>
        <div className="mt-8 max-w-3xl"><SafetyNotice /></div>
      </section>
    </>
  );
}