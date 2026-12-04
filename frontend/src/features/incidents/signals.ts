import type { ComponentScore } from "@/types";

import { domainLabel, formatDistance } from "./shared";

/** Correlation signals with plain-language labels; `technical` keeps the engineering term for Technical details. */
export const SIGNALS = [
  { key: "spatial", label: "Reports are close together", technical: "Spatial proximity", core: true },
  { key: "dependency", label: "How infrastructure is connected", technical: "Infrastructure dependency", core: true },
  { key: "semantic", label: "Reports describe similar problems", technical: "Semantic similarity", core: true },
  { key: "temporal", label: "Reported around the same time", technical: "Temporal proximity", core: true },
  { key: "history", label: "Similar problems here before", technical: "Historical pattern", core: false },
] as const;

const num = (value: unknown) => (typeof value === "number" && Number.isFinite(value) ? value : null);

function duration(hours: number): string {
  if (hours < 1) {
    const minutes = Math.max(1, Math.round(hours * 60));
    return `${minutes} minute${minutes === 1 ? "" : "s"}`;
  }
  if (hours < 48) {
    const h = Math.round(hours);
    return `${h} hour${h === 1 ? "" : "s"}`;
  }
  return `${Math.round(hours / 24)} days`;
}

const present = (c: ComponentScore | undefined): c is ComponentScore => !!c && !c.missing && c.score !== null;

/** Qualitative word for a 0–1 heuristic signal (display only; the number is shown in Technical details). */
export function signalStrength(c: ComponentScore | undefined): string {
  if (!present(c)) return "Not available";
  const score = c.score ?? 0;
  return score >= 0.67 ? "Strong" : score >= 0.34 ? "Moderate" : score > 0 ? "Weak" : "None";
}

/** One plain sentence per signal, built from the stored evidence values. */
export function describeSignal(key: string, c: ComponentScore | undefined): string {
  if (!present(c)) {
    return key === "history"
      ? "No earlier incidents nearby. This is left out, not counted against the connection."
      : "Not available for one or both reports, so it adds nothing to the connection.";
  }
  const evidence = c.evidence ?? {};
  const score = c.score ?? 0;
  switch (key) {
    case "spatial": {
      const distance = num(evidence.distance_m);
      const radius = num(evidence.radius_m);
      const area = radius ? `the ${formatDistance(radius)} search area` : "the search area";
      return distance === null ? c.explanation ?? "" : `About ${formatDistance(distance)} apart, ${score > 0 ? "inside" : "outside"} ${area}.`;
    }
    case "temporal": {
      const hours = num(evidence.hours_apart);
      return hours === null ? c.explanation ?? "" : `Reported ${duration(hours)} apart${score > 0 ? "" : ", outside the time window"}.`;
    }
    case "semantic":
      return score >= 0.67 ? "The descriptions are very similar." : score >= 0.34 ? "The descriptions are partly similar." : "The descriptions are only loosely similar.";
    case "dependency": {
      const pair = Array.isArray(evidence.best_domains) ? (evidence.best_domains as string[]) : null;
      if (!pair || pair.length < 2 || score <= 0) return "No known connection between these types of infrastructure.";
      return pair[0] === pair[1]
        ? `Both reports concern ${domainLabel(pair[0])}.`
        : `${domainLabel(pair[0])} and ${domainLabel(pair[1])} infrastructure can affect each other. This is a possible link, not a confirmed cause.`;
    }
    case "history": {
      const n = num(evidence.prior_incidents);
      return n ? `${n} earlier incident${n === 1 ? "" : "s"} nearby involved the same kinds of problem.` : "Earlier incidents nearby involved the same kinds of problem.";
    }
    default:
      return c.explanation ?? "";
  }
}
