import { FlaskConical, MapPinned } from "lucide-react";
import { Link, Outlet } from "react-router-dom";

import { BrandMark } from "@/components/BrandMark";
import { SimulatedNotice } from "@/components/States";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/features/auth/AuthContext";
import { homeFor } from "@/features/auth/routeGuard";
import { useArea, type Area } from "@/theme/ThemeProvider";

export function PublicLayout({ area = "public" }: { area?: Area }) {
  useArea(area);
  const { status, user } = useAuth();
  return (
    <div className="flex min-h-screen flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded focus:bg-card focus:px-3 focus:py-2">
        Skip to content
      </a>
      <header className="border-b">
        <div className="container flex h-16 items-center justify-between gap-3">
          <Link to="/" aria-label="CivicStein home"><BrandMark /></Link>
          <nav className="flex items-center gap-1 sm:gap-2" aria-label="Primary">
            <ThemeToggle />
            <Button asChild variant="ghost" size="sm">
              <Link to="/map" aria-label="Public map"><MapPinned aria-hidden="true" /><span className="hidden sm:inline">Public map</span></Link>
            </Button>
            <Button asChild size="sm">
              <Link to="/demo" aria-label="Demo Access">
                <FlaskConical aria-hidden="true" className="hidden sm:block" /><span className="sm:hidden">Demo</span><span className="hidden sm:inline">Demo Access</span>
              </Link>
            </Button>
            {status === "authenticated" && user ? (
              <Button asChild variant="outline" size="sm"><Link to={homeFor(user.role)}>My workspace</Link></Button>
            ) : (
              <>
                <Button asChild variant="ghost" size="sm">
                  <Link to="/login" aria-label="Citizen login"><span className="sm:hidden">Login</span><span className="hidden sm:inline">Citizen login</span></Link>
                </Button>
                <Button asChild variant="outline" size="sm" className="hidden sm:inline-flex"><Link to="/register">Create account</Link></Button>
              </>
            )}
          </nav>
        </div>
      </header>
      <main id="main" className="flex-1"><Outlet /></main>
      <footer className="border-t">
        <div className="container flex flex-col gap-2 py-6 sm:flex-row sm:items-center sm:justify-between">
          <SimulatedNotice />
          <nav aria-label="Staff portals" className="flex flex-wrap gap-4 text-xs">
            <Link to="/official/login" className="text-muted-foreground underline-offset-4 hover:text-foreground hover:underline">Department login</Link>
            <Link to="/admin/login" className="text-muted-foreground underline-offset-4 hover:text-foreground hover:underline">Admin login</Link>
            <span className="text-muted-foreground">Connecting failures. Reviving cities. · MIT licensed</span>
          </nav>
        </div>
      </footer>
    </div>
  );
}