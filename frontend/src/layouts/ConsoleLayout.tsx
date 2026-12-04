import { LogOut, Menu, type LucideIcon } from "lucide-react";
import { useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";

import { BrandMark } from "@/components/BrandMark";
import { UpcomingTag } from "@/components/States";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/features/auth/AuthContext";
import { loginPathFor } from "@/features/auth/routeGuard";
import { cn } from "@/lib/utils";
import { ROLE_LABELS } from "@/utils/messages";
import { useArea } from "@/theme/ThemeProvider";

export interface ConsoleNavItem {
  label: string;
  icon: LucideIcon;
  to?: string;
  end?: boolean;
}

/** Desktop-first, dark-first shell shared by the official and administration consoles. */
export function ConsoleLayout({ section, nav }: { section: string; nav: ConsoleNavItem[] }) {
  useArea("staff");
  const { user, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);

  // Breadcrumb derives from the active route, not a static label.
  const active = [...nav].filter((item) => item.to).sort((a, b) => (b.to?.length ?? 0) - (a.to?.length ?? 0))
    .find((item) => item.to && (item.end ? location.pathname === item.to : location.pathname.startsWith(item.to)));

  const trail = active?.to ? breadcrumbTrail(location.pathname, active.to) : [];

  async function signOut() {
    const portalLogin = user ? loginPathFor(user.role) : "/login";
    await logout();
    navigate(portalLogin, { replace: true });
  }

  const sidebar = (
    <nav aria-label={section} className="flex h-full flex-col gap-1 p-3">
      {nav.map((item) =>
        item.to ? (
          <NavLink
            key={item.label}
            to={item.to}
            end={item.end}
            onClick={() => setOpen(false)}
            className={({ isActive }) =>
              cn("flex min-h-11 items-center gap-3 rounded-md px-3 text-sm font-medium",
                isActive ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground")
            }
          >
            <item.icon className="size-4" aria-hidden="true" />{item.label}
          </NavLink>
        ) : (
          <span key={item.label} aria-disabled="true" className="flex min-h-11 items-center justify-between gap-3 rounded-md px-3 text-sm text-muted-foreground/70">
            <span className="flex items-center gap-3"><item.icon className="size-4" aria-hidden="true" />{item.label}</span>
            <UpcomingTag />
          </span>
        ),
      )}
      <div className="mt-auto rounded-md border p-3 text-sm">
        <p className="truncate font-semibold">{user?.display_name}</p>
        <p className="truncate text-xs text-muted-foreground">
          {user ? ROLE_LABELS[user.role] : ""}{user?.department_name ? ` · ${user.department_name}` : ""}
        </p>
        <Button variant="ghost" size="sm" className="mt-2 w-full justify-start" onClick={signOut}>
          <LogOut />Sign out
        </Button>
      </div>
    </nav>
  );

  return (
    <div className="flex min-h-screen">
      <aside className="hidden w-64 shrink-0 border-r bg-card lg:block">
        <div className="flex h-16 items-center border-b px-4"><Link to="/" aria-label="CivicStein home"><BrandMark /></Link></div>
        {sidebar}
      </aside>
      {open ? (
        <div className="fixed inset-0 z-40 lg:hidden">
          <button className="absolute inset-0 bg-black/60" aria-label="Close menu" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-72 border-r bg-card">
            <div className="flex h-16 items-center border-b px-4"><BrandMark /></div>
            {sidebar}
          </aside>
        </div>
      ) : null}
      <div className="flex min-w-0 flex-1 flex-col">
        {user?.sandbox && <div className="flex flex-wrap items-center justify-between gap-2 border-b border-lime/40 bg-lime/10 px-4 py-2 text-sm">
          <span>Public sandbox · Read-only</span>
          <Link className="font-semibold underline" to="/demo">Switch demo role</Link>
        </div>}
        <header className="flex h-16 items-center justify-between gap-3 border-b px-4 lg:px-8">
          <div className="flex min-w-0 items-center gap-2">
            <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Open menu" onClick={() => setOpen(true)}><Menu /></Button>
            <nav aria-label="Breadcrumb" className="truncate text-sm">
              <span className="text-muted-foreground">{section}</span>
              <span className="px-2 text-muted-foreground">/</span>
              {trail.length > 0 && active?.to ? (
                <>
                  <Link to={active.to} className="text-muted-foreground underline-offset-4 hover:underline">{active.label}</Link>
                  {trail.map((crumb, index) => (
                    <span key={crumb}>
                      <span className="px-2 text-muted-foreground">/</span>
                      <span className={cn(index === trail.length - 1 ? "font-semibold" : "text-muted-foreground",
                        /^[A-Z]{3}-\d{4}-/.test(crumb) && "font-mono")}
                        aria-current={index === trail.length - 1 ? "page" : undefined}>{crumb}</span>
                    </span>
                  ))}
                </>
              ) : (
                <span className="font-semibold" aria-current="page">{active?.label ?? "Overview"}</span>
              )}
            </nav>
          </div>
          <ThemeToggle />
        </header>
        <main id="main" className="min-w-0 flex-1 p-4 lg:p-8"><Outlet /></main>
      </div>
    </div>
  );
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Route segments below the active nav item, e.g. `INC-2026-7KQ4M2XA`. UUIDs are shortened. */
export function breadcrumbTrail(pathname: string, base: string): string[] {
  if (!pathname.startsWith(`${base}/`)) return [];
  return pathname.slice(base.length + 1).split("/").filter(Boolean).map((segment) => {
    let decoded = segment;
    try {
      decoded = decodeURIComponent(segment);
    } catch {
      // keep the raw segment
    }
    if (UUID.test(decoded)) return `Proposal ${decoded.slice(0, 8)}`;
    return SEGMENT_LABELS[decoded] ?? decoded;
  });
}

/** Readable labels for fixed route words; references such as INC-/TSK- pass through unchanged. */
const SEGMENT_LABELS: Record<string, string> = {
  repair: "Repair plan", closure: "Closure", analysis: "Incident analysis", intelligence: "Incident analysis", graph: "Connections",
  evidence: "Reports and references", hypotheses: "Possible causes", risks: "Future risks",
};
