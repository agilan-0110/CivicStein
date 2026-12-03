import { ClipboardList, Network } from "lucide-react";

import { EmptyState } from "@/components/States";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/features/auth/AuthContext";
import { ROLE_LABELS } from "@/utils/messages";

/** Screen 14 shell: honest empty overview until incidents and tasks exist. */
export function OfficialOverview() {
  const { user } = useAuth();
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold">Command Center</h1>
        <p className="mt-1 text-muted-foreground">
          {user ? ROLE_LABELS[user.role] : ""} · {user?.department_name ?? "No department assigned"}
        </p>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Your department</CardTitle>
            <CardDescription>{user?.department_name ?? "Not assigned"}. You can only see incidents and tasks for this department.</CardDescription>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Approvals</CardTitle>
            <CardDescription>Complex correlations and cross-department repair plans will require your authorized approval.</CardDescription>
          </CardHeader>
        </Card>
      </div>
      <EmptyState icon={Network} title="No incidents yet">
        Citizen complaint intake and incident correlation arrive in the next release. Nothing here is simulated.
      </EmptyState>
      <EmptyState icon={ClipboardList} title="No department tasks yet">
        Repair tasks with dependencies will appear here once incidents are approved.
      </EmptyState>
    </div>
  );
}