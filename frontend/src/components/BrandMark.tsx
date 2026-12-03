import { cn } from "@/lib/utils";

/** Geometric connected-node mark from the approved Stitch identity (no "CS" monogram). */
export function BrandMark({ className, withText = true }: { className?: string; withText?: boolean }) {
  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      <svg viewBox="0 0 64 64" className="size-9 shrink-0" aria-hidden="true">
        <rect width="64" height="64" rx="14" className="fill-graphite dark:fill-surface" />
        <g stroke="#C5F36B" strokeWidth="3" strokeLinecap="round">
          <line x1="32" y1="32" x2="16" y2="18" />
          <line x1="32" y1="32" x2="48" y2="18" />
          <line x1="32" y1="32" x2="16" y2="46" />
          <line x1="32" y1="32" x2="48" y2="46" />
        </g>
        <g fill="#C5F36B">
          <circle cx="32" cy="32" r="7" />
          <circle cx="16" cy="18" r="5" />
          <circle cx="48" cy="18" r="5" />
          <circle cx="16" cy="46" r="5" />
          <circle cx="48" cy="46" r="5" />
        </g>
      </svg>
      {withText ? <span className="font-heading text-xl font-bold tracking-tight">CivicStein</span> : <span className="sr-only">CivicStein</span>}
    </span>
  );
}