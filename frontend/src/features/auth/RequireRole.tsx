import { ShieldAlert } from "lucide-react";
import type { ReactNode } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";

import { EmptyState, LoadingScreen } from "@/components/States";
import { Button } from "@/components/ui/button";
import type { Role } from "@/types";

import { useAuth } from "./AuthContext";
import { decideRoute, homeFor, PORTALS, portalForRoles } from "./routeGuard";

export function RequireRole({ roles, children }: { roles: readonly Role[]; children: ReactNode }) {
  const { status, user } = useAuth();
  const location = useLocation();
  const decision = decideRoute(status, user, roles);

  if (decision === "loading") return <LoadingScreen label="Checking your session" />;
  if (decision === "redirectToLogin") {
    // Send visitors to the portal that serves this route's roles.
    const loginPath = PORTALS[portalForRoles(roles)].loginPath;
    const returnTo = encodeURIComponent(location.pathname + location.search);
    return <Navigate to={`${loginPath}?returnTo=${returnTo}`} replace />;
  }
  if (decision === "notAuthorized" && user) {
    return (
      <div className="container py-16">
        <EmptyState
          icon={ShieldAlert}
          title="You do not have access to this area"
          action={<Button asChild variant="outline"><Link to={homeFor(user.role)}>Go to your workspace</Link></Button>}
        >
          Your account role does not include this workspace.
        </EmptyState>
      </div>
    );
  }
  return <>{children}</>;
}