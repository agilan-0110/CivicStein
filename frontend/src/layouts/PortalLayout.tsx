import { ArrowLeft } from "lucide-react";
import { Link, Outlet } from "react-router-dom";

import { BrandMark } from "@/components/BrandMark";
import { SimulatedNotice } from "@/components/States";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useArea } from "@/theme/ThemeProvider";

/** Dark-first Graphite & Lime shell for the department and administrator portals. */
export function PortalLayout({ label }: { label: string }) {
  useArea("staff");
  return (
    <div className="flex min-h-screen flex-col">
      <header className="border-b">
        <div className="container flex h-16 items-center justify-between gap-3">
          <span className="flex items-center gap-3">
            <Link to="/" aria-label="CivicStein home"><BrandMark /></Link>
            <Badge tone="brand">{label}</Badge>
          </span>
          <span className="flex items-center gap-1">
            <Button asChild variant="ghost" size="sm"><Link to="/"><ArrowLeft />Home</Link></Button>
            <ThemeToggle />
          </span>
        </div>
      </header>
      <main id="main" className="flex-1"><Outlet /></main>
      <footer className="border-t">
        <div className="container py-6"><SimulatedNotice /></div>
      </footer>
    </div>
  );
}