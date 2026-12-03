import { ArrowLeft } from "lucide-react";
import { Link, Outlet, useLocation } from "react-router-dom";

import { BrandMark } from "@/components/BrandMark";
import { SimulatedNotice } from "@/components/States";
import { ThemeToggle } from "@/components/ThemeToggle";
import { cn } from "@/lib/utils";
import { useArea } from "@/theme/ThemeProvider";

import { ReportDraftProvider } from "./ReportDraft";

const STEPS = [
  { path: "/report", label: "Describe" },
  { path: "/report/evidence", label: "Evidence" },
  { path: "/report/location", label: "Location" },
  { path: "/report/review", label: "Review" },
];

/** Mobile-first reporting shell (Screens 06 to 10). Open to guests and citizens. */
export function ReportLayout() {
  useArea("citizen");
  const { pathname } = useLocation();
  const current = STEPS.findIndex((s) => s.path === pathname);
  return (
    <ReportDraftProvider>
      <div className="mx-auto flex min-h-screen max-w-2xl flex-col">
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between gap-2 border-b bg-background/95 px-4 backdrop-blur">
          <Link to="/" aria-label="Leave the report and go home" className="flex items-center gap-2"><ArrowLeft className="size-4" /><BrandMark withText={false} /></Link>
          <h1 className="font-heading text-lg font-semibold">Report an Issue</h1>
          <ThemeToggle />
        </header>
        {current >= 0 ? (
          <ol className="grid grid-cols-4 gap-1 px-4 pt-4" aria-label="Report steps">
            {STEPS.map((step, index) => (
              <li key={step.path} aria-current={index === current ? "step" : undefined} className="space-y-1 text-center text-xs font-medium">
                <span className={cn("block h-1.5 rounded-full", index <= current ? "bg-primary" : "bg-muted")} />
                <span className={index === current ? "text-foreground" : "text-muted-foreground"}>{index + 1}. {step.label}</span>
              </li>
            ))}
          </ol>
        ) : null}
        <main id="main" className="flex-1 px-4 pb-10 pt-5"><Outlet /></main>
        <footer className="px-4 pb-6"><SimulatedNotice className="text-center" /></footer>
      </div>
    </ReportDraftProvider>
  );
}
