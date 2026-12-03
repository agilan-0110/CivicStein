import { FileText, Home, Map, UserRound } from "lucide-react";
import { NavLink, Outlet } from "react-router-dom";

import { BrandMark } from "@/components/BrandMark";
import { ThemeToggle } from "@/components/ThemeToggle";
import { cn } from "@/lib/utils";
import { useArea } from "@/theme/ThemeProvider";

const NAV = [
  { to: "/citizen", label: "Home", icon: Home, end: true },
  { to: null, label: "Map", icon: Map },
  { to: "/citizen/reports", label: "Reports", icon: FileText },
  { to: "/citizen/profile", label: "Profile", icon: UserRound },
] as const;

/** Mobile-first citizen shell with a bottom tab bar. */
export function CitizenLayout() {
  useArea("citizen");
  return (
    <div className="mx-auto flex min-h-screen max-w-2xl flex-col">
      <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b bg-background/95 px-4 backdrop-blur">
        <BrandMark />
        <ThemeToggle />
      </header>
      <main id="main" className="flex-1 px-4 pb-28 pt-5"><Outlet /></main>
      <nav aria-label="Citizen" className="fixed inset-x-0 bottom-0 z-30 border-t bg-card">
        <ul className="mx-auto grid max-w-2xl grid-cols-4">
          {NAV.map((item) => (
            <li key={item.label}>
              {item.to ? (
                <NavLink
                  to={item.to}
                  end={"end" in item}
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
              ) : (
                <span className="flex min-h-16 flex-col items-center justify-center gap-1 text-xs text-muted-foreground/70" aria-disabled="true" title="Available in a later release">
                  <span className="px-4 py-1"><item.icon className="size-5" aria-hidden="true" /></span>
                  {item.label}
                </span>
              )}
            </li>
          ))}
        </ul>
      </nav>
    </div>
  );
}