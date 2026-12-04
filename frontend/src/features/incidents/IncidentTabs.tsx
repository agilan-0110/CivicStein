import { Link } from "react-router-dom";

import { cn } from "@/lib/utils";

import { useConsoleBase } from "./shared";

export type IncidentSection = "overview" | "analysis" | "repair" | "closure";

const SECTIONS: { key: IncidentSection; label: string; path: string }[] = [
  { key: "overview", label: "Overview", path: "" },
  { key: "analysis", label: "Incident Analysis", path: "/analysis" },
  { key: "repair", label: "Repair Plan", path: "/repair" },
  { key: "closure", label: "Closure", path: "/closure" },
];

/** Incident-level navigation shared by the overview, analysis, repair plan and closure pages. */
export function IncidentTabs({ reference, current, merged = false }: {
  reference: string;
  current: IncidentSection;
  /** Merged incidents have no repair plan or closure of their own. */
  merged?: boolean;
}) {
  const base = useConsoleBase();
  const root = `${base}/incidents/${encodeURIComponent(reference)}`;
  const sections = merged ? SECTIONS.filter((s) => s.key === "overview" || s.key === "analysis") : SECTIONS;
  return (
    <nav aria-label="Incident sections" className="-mx-1 overflow-x-auto border-b">
      <ul className="flex min-w-max gap-1 px-1">
        {sections.map((s) => {
          const active = s.key === current;
          return (
            <li key={s.key}>
              <Link to={`${root}${s.path}`} aria-current={active ? "page" : undefined}
                className={cn("inline-flex min-h-11 items-center border-b-2 px-3 text-sm",
                  active ? "border-lime font-semibold text-foreground" : "border-transparent text-muted-foreground hover:text-foreground")}>
                {s.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
