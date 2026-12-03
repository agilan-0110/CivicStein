import { useCallback, useEffect, useState } from "react";

import { ErrorState, LoadingScreen } from "@/components/States";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { adminService } from "@/services/adminService";
import { errorMessage } from "@/utils/messages";

interface Counts {
  users: number;
  citizens: number;
  staff: number;
  pending: number;
  departments: number;
}

/** Screen 30 shell: every figure comes from the live API. */
export function AdminOverview() {
  const [counts, setCounts] = useState<Counts | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [all, citizens, officials, supervisors, departments] = await Promise.all([
        adminService.listUsers({ page_size: 1 }),
        adminService.listUsers({ role: "citizen", page_size: 1 }),
        adminService.listUsers({ role: "official", page_size: 1 }),
        adminService.listUsers({ role: "supervisor", page_size: 1 }),
        adminService.departments(),
      ]);
      const inactive = await adminService.listUsers({ is_active: "false", page_size: 100 });
      setCounts({
        users: all.total,
        citizens: citizens.total,
        staff: officials.total + supervisors.total,
        pending: inactive.items.filter((u) => u.activation_pending).length,
        departments: departments.length,
      });
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!counts) return <LoadingScreen label="Loading account totals" />;

  const tiles = [
    ["Accounts", counts.users, "All registered and provisioned accounts"],
    ["Citizens", counts.citizens, "Self-registered citizen accounts"],
    ["Department staff", counts.staff, "Officials and supervisors"],
    ["Awaiting activation", counts.pending, "Provisioned accounts without a password yet"],
    ["Departments", counts.departments, "Fixed infrastructure domains"],
  ] as const;

  return (
    <div className="space-y-6">
      <h1 className="text-3xl font-bold">Administration</h1>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        {tiles.map(([label, value, hint]) => (
          <Card key={label}>
            <CardHeader>
              <CardDescription>{label}</CardDescription>
              <CardTitle className="font-heading text-3xl">{value}</CardTitle>
              <p className="text-xs text-muted-foreground">{hint}</p>
            </CardHeader>
          </Card>
        ))}
      </div>
    </div>
  );
}