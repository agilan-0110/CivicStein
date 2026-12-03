import { Building2, ClipboardList, LayoutDashboard, Network, Sparkles, Users } from "lucide-react";
import { Link, Route, Routes } from "react-router-dom";

import { EmptyState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { AdminDepartments } from "@/features/admin/AdminDepartments";
import { AdminOverview } from "@/features/admin/AdminOverview";
import { AdminUsers } from "@/features/admin/AdminUsers";
import { ActivatePage } from "@/features/auth/ActivatePage";
import { AdminLoginPage, CitizenLoginPage, DepartmentLoginPage } from "@/features/auth/LoginPage";
import { RegisterPage } from "@/features/auth/RegisterPage";
import { RequireRole } from "@/features/auth/RequireRole";
import { CitizenHome } from "@/features/citizen/CitizenHome";
import { CitizenProfile } from "@/features/citizen/CitizenProfile";
import { OfficialOverview } from "@/features/department/OfficialOverview";
import { LandingPage } from "@/features/public/LandingPage";
import { CitizenLayout } from "@/layouts/CitizenLayout";
import { ConsoleLayout, type ConsoleNavItem } from "@/layouts/ConsoleLayout";
import { PortalLayout } from "@/layouts/PortalLayout";
import { PublicLayout } from "@/layouts/PublicLayout";

const OFFICIAL_NAV: ConsoleNavItem[] = [
  { label: "Overview", icon: LayoutDashboard, to: "/official", end: true },
  { label: "Incidents", icon: Network },
  { label: "Tasks", icon: ClipboardList },
  { label: "Intelligence", icon: Sparkles },
];

const ADMIN_NAV: ConsoleNavItem[] = [
  { label: "Overview", icon: LayoutDashboard, to: "/admin", end: true },
  { label: "Users", icon: Users, to: "/admin/users" },
  { label: "Departments", icon: Building2, to: "/admin/departments" },
];

function NotFound() {
  return (
    <div className="container py-16">
      <EmptyState title="Page not found" action={<Button asChild variant="outline"><Link to="/">Back to home</Link></Button>}>
        The page you requested does not exist.
      </EmptyState>
    </div>
  );
}

export function App() {
  return (
    <Routes>
      <Route element={<PublicLayout />}>
        <Route index element={<LandingPage />} />
        <Route path="*" element={<NotFound />} />
      </Route>
      <Route element={<PublicLayout area="citizen" />}>
        <Route path="login" element={<CitizenLoginPage />} />
        <Route path="register" element={<RegisterPage />} />
        <Route path="activate" element={<ActivatePage />} />
      </Route>
      <Route element={<PortalLayout label="Department portal" />}>
        <Route path="official/login" element={<DepartmentLoginPage />} />
      </Route>
      <Route element={<PortalLayout label="Administration" />}>
        <Route path="admin/login" element={<AdminLoginPage />} />
      </Route>
      <Route path="citizen" element={<RequireRole roles={["citizen"]}><CitizenLayout /></RequireRole>}>
        <Route index element={<CitizenHome />} />
        <Route path="profile" element={<CitizenProfile />} />
      </Route>
      <Route path="official" element={<RequireRole roles={["official", "supervisor"]}><ConsoleLayout section="Command Center" nav={OFFICIAL_NAV} /></RequireRole>}>
        <Route index element={<OfficialOverview />} />
      </Route>
      <Route path="admin" element={<RequireRole roles={["admin"]}><ConsoleLayout section="Administration" nav={ADMIN_NAV} /></RequireRole>}>
        <Route index element={<AdminOverview />} />
        <Route path="users" element={<AdminUsers />} />
        <Route path="departments" element={<AdminDepartments />} />
      </Route>
    </Routes>
  );
}