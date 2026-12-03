import { cva, type VariantProps } from "class-variance-authority";
import type { HTMLAttributes } from "react";

import { cn } from "@/lib/utils";

// Status colours carry meaning; lime is the brand accent, not a success signal.
const badgeVariants = cva("inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold", {
  variants: {
    tone: {
      neutral: "bg-muted text-muted-foreground",
      brand: "bg-primary text-primary-foreground",
      success: "bg-success/15 text-success dark:text-green-400",
      info: "bg-info/15 text-info dark:text-blue-300",
      warning: "bg-warning/15 text-amber-800 dark:text-amber-300",
      critical: "bg-critical/15 text-critical dark:text-red-300",
    },
  },
  defaultVariants: { tone: "neutral" },
});

export function Badge({ className, tone, ...props }: HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ tone }), className)} {...props} />;
}