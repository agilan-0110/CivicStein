import { FileText, Home, Map, UserRound } from "lucide-react";
import { Link, NavLink, Outlet } from "react-router-dom";

import { BrandMark } from "@/components/BrandMark";
import { ThemeToggle } from "@/components/ThemeToggle";
import { useAuth } from "@/features/auth/AuthContext";
import { cn } from "@/lib/utils";
import { useArea } from "@/theme/ThemeProvider";

const NAV = [
  { to: "/citizen", label: "Home", icon: Home, end: true },
  { to: "/citizen/map", label: "Map", icon: Map, end: false },
  { to: "/citizen/reports", label: "Reports", icon: FileText, end: false },
  { to: "/citizen/profile", label: "Profile", icon: UserRound, end: false },
] as const;

/** Mobile-first citizen shell with a bottom tab bar. */
export function CitizenLayout() {
  useArea("citizen");
  const { user } = useAuth();
  return (
    <div className="mx-auto flex min-h-screen max-w-2xl flex-col">
      <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b bg-background/95 px-4 backdrop-blur">
        <BrandMark />
        <ThemeToggle />
      </header>
      {user?.sandbox && <div className="flex flex-wrap items-center justify-between gap-2 border-b border-lime/40 bg-lime/10 px-4 py-2 text-sm">
        <span>Public sandbox · Read-only</span>
        <Link className="font-semibold underline" to="/demo">Switch demo role</Link>
      </div>}
      <main id="main" className="flex-1 px-4 pb-28 pt-5"><Outlet /></main>
      <nav aria-label="Citizen" className="fixed inset-x-0 bottom-0 z-30 border-t bg-card">
        <ul className="mx-auto grid max-w-2xl grid-cols-4">
          {NAV.map((item) => (
            <li key={item.label}>
              <NavLink
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  cn("flex min-h-16 flex-col items-center justify-center gap-1 text-xs font-medium",
                    isActive ? "text-foreground" : "text-muted-foreground")
                }
              >
                {({ isActive }) => (
                  <>
                    <span className={cn("rounded-full px-4 py-1", isActive && "bg-primary text-primary-foreground")}>
                      <item.icon className="size-5" aria-hidden="true" />
                    </span>
                    {item.label}
                  </>
                )}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
    </div>
  );
}
