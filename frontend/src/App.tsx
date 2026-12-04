import { Building2, ClipboardList, Gauge, GitCompare, LayoutDashboard, Network, Users } from "lucide-react";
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
import { CitizenReportDetail, MyReports } from "@/features/citizen/MyReports";
import { TrackPage } from "@/features/complaints/TrackPage";
import { ReportLayout } from "@/features/report/ReportLayout";
import { ConfirmationPage, DescribeStep, EvidenceStep, LocationStep, ReviewStep } from "@/features/report/steps";
import { OfficialOverview } from "@/features/department/OfficialOverview";
import { CorrelationWorkspace } from "@/features/incidents/CorrelationWorkspace";
import { IncidentDetail } from "@/features/incidents/IncidentDetail";
import { IncidentList } from "@/features/incidents/IncidentList";
import { IncidentAnalysisPage } from "@/features/incidents/intelligence/IncidentAnalysisPage";
import { IntelligenceWorkspace } from "@/features/incidents/intelligence/IntelligenceWorkspace";
import { DemoAccessPage } from "@/features/public/DemoAccessPage";
import { LandingPage } from "@/features/public/LandingPage";
import { PublicIncidentDetail } from "@/features/public/PublicIncidentDetail";
import { PublicMap } from "@/features/public/PublicMap";
import { ClosurePage } from "@/features/tasks/ClosurePage";
import { RepairPlanPage } from "@/features/tasks/RepairPlanPage";
import { TaskDetail } from "@/features/tasks/TaskDetail";
import { TaskQueue } from "@/features/tasks/TaskQueue";
import { CitizenLayout } from "@/layouts/CitizenLayout";
import { ConsoleLayout, type ConsoleNavItem } from "@/layouts/ConsoleLayout";
import { PortalLayout } from "@/layouts/PortalLayout";
import { PublicLayout } from "@/layouts/PublicLayout";

const OFFICIAL_NAV: ConsoleNavItem[] = [
  { label: "Overview", icon: LayoutDashboard, to: "/official", end: true },
  { label: "Incidents", icon: Network, to: "/official/incidents" },
  { label: "Correlations", icon: GitCompare, to: "/official/correlations" },
  { label: "Tasks", icon: ClipboardList, to: "/official/tasks" },
];

const ADMIN_NAV: ConsoleNavItem[] = [
  { label: "Overview", icon: LayoutDashboard, to: "/admin", end: true },
  { label: "Users", icon: Users, to: "/admin/users" },
  { label: "Departments", icon: Building2, to: "/admin/departments" },
  { label: "Command Center", icon: Gauge, to: "/admin/command" },
  { label: "Incidents", icon: Network, to: "/admin/incidents" },
  { label: "Correlations", icon: GitCompare, to: "/admin/correlations" },
  { label: "Tasks", icon: ClipboardList, to: "/admin/tasks" },
];

const repairRoutes = (
  <>
    <Route path="incidents/:reference/repair" element={<RepairPlanPage />} />
    <Route path="incidents/:reference/closure" element={<ClosurePage />} />
    <Route path="tasks" element={<TaskQueue />} />
    <Route path="tasks/:reference" element={<TaskDetail />} />
  </>
);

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
        <Route path="map" element={<PublicMap />} />
        <Route path="map/:reference" element={<PublicIncidentDetail />} />
        <Route path="demo" element={<DemoAccessPage />} />
        <Route path="*" element={<NotFound />} />
      </Route>
      <Route element={<PublicLayout area="citizen" />}>
        <Route path="login" element={<CitizenLoginPage />} />
        <Route path="register" element={<RegisterPage />} />
        <Route path="activate" element={<ActivatePage />} />
        <Route path="track" element={<TrackPage />} />
      </Route>
      <Route path="report" element={<ReportLayout />}>
        <Route index element={<DescribeStep />} />
        <Route path="evidence" element={<EvidenceStep />} />
        <Route path="location" element={<LocationStep />} />
        <Route path="review" element={<ReviewStep />} />
        <Route path="submitted" element={<ConfirmationPage />} />
      </Route>
      <Route element={<PortalLayout label="Department portal" />}>
        <Route path="official/login" element={<DepartmentLoginPage />} />
      </Route>
      <Route element={<PortalLayout label="Administration" />}>
        <Route path="admin/login" element={<AdminLoginPage />} />
      </Route>
      <Route path="citizen" element={<RequireRole roles={["citizen"]}><CitizenLayout /></RequireRole>}>
        <Route index element={<CitizenHome />} />
        <Route path="map" element={<PublicMap variant="citizen" />} />
        <Route path="map/:reference" element={<PublicIncidentDetail backTo="/citizen/map" />} />
        <Route path="profile" element={<CitizenProfile />} />
        <Route path="reports" element={<MyReports />} />
        <Route path="reports/:reference" element={<CitizenReportDetail />} />
      </Route>
      <Route path="official" element={<RequireRole roles={["official", "supervisor"]}><ConsoleLayout section="Command Center" nav={OFFICIAL_NAV} /></RequireRole>}>
        <Route index element={<OfficialOverview />} />
        <Route path="incidents" element={<IncidentList />} />
        <Route path="incidents/:reference" element={<IncidentDetail />} />
        <Route path="incidents/:reference/analysis" element={<IncidentAnalysisPage />} />
        <Route path="incidents/:reference/intelligence/:tab" element={<IntelligenceWorkspace />} />
        <Route path="correlations" element={<CorrelationWorkspace />} />
        <Route path="correlations/:candidateId" element={<CorrelationWorkspace />} />
        {repairRoutes}
      </Route>
      <Route path="admin" element={<RequireRole roles={["admin"]}><ConsoleLayout section="Administration" nav={ADMIN_NAV} /></RequireRole>}>
        <Route index element={<AdminOverview />} />
        <Route path="users" element={<AdminUsers />} />
        <Route path="departments" element={<AdminDepartments />} />
        <Route path="command" element={<OfficialOverview />} />
        <Route path="incidents" element={<IncidentList />} />
        <Route path="incidents/:reference" element={<IncidentDetail />} />
        <Route path="incidents/:reference/analysis" element={<IncidentAnalysisPage />} />
        <Route path="incidents/:reference/intelligence/:tab" element={<IntelligenceWorkspace />} />
        <Route path="correlations" element={<CorrelationWorkspace />} />
        <Route path="correlations/:candidateId" element={<CorrelationWorkspace />} />
        {repairRoutes}
      </Route>
    </Routes>
  );
}