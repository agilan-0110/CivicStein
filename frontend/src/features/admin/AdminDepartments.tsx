import { useCallback, useEffect, useState } from "react";

import { ErrorState, LoadingScreen } from "@/components/States";
import { DOMAINS } from "@/features/domains";
import { adminService } from "@/services/adminService";
import type { Department } from "@/types";
import { errorMessage } from "@/utils/messages";

/** Screen 32 (read-only): the five domains are fixed, so there is no "register domain" control. */
export function AdminDepartments() {
  const [departments, setDepartments] = useState<Department[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setDepartments(await adminService.departments());
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!departments) return <LoadingScreen label="Loading departments" />;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold">Departments</h1>
        <p className="mt-1 text-muted-foreground">The five infrastructure domains are fixed for this release.</p>
      </div>
      <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {departments.map((department) => {
          const domain = DOMAINS.find((d) => d.code === department.code);
          const Icon = domain?.icon;
          return (
            <li key={department.id} className="flex gap-4 rounded-lg border bg-card p-5">
              {Icon ? <span className="flex size-11 shrink-0 items-center justify-center rounded-md bg-muted"><Icon className="size-5" aria-hidden="true" /></span> : null}
              <div>
                <p className="font-semibold">{department.name}</p>
                <p className="text-sm text-muted-foreground">{domain?.description}</p>
                <p className="mt-2 text-sm">{department.user_count ?? 0} staff account{department.user_count === 1 ? "" : "s"}</p>
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}