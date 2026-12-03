import { Copy, Loader2, Plus, Search } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { EmptyState, ErrorState, InlineAlert, LoadingScreen } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input, Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/features/auth/AuthContext";
import { adminService, type UserFilters } from "@/services/adminService";
import type { Department, ProvisionResult, Role, User, UserList } from "@/types";
import { errorMessage, ROLE_LABELS } from "@/utils/messages";

type StaffRole = Exclude<Role, "citizen">;

function ActivationLink({ result }: { result: ProvisionResult }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="space-y-3">
      <InlineAlert tone="info">
        Share this link privately with {result.user.display_name}. It is shown only once, works once and expires{" "}
        {new Date(result.activation_expires_at).toLocaleString()}.
      </InlineAlert>
      <code className="block break-all rounded-md border bg-muted p-3 text-xs">{result.activation_link}</code>
      <Button
        variant="outline"
        onClick={async () => {
          await navigator.clipboard.writeText(result.activation_link);
          setCopied(true);
        }}
      >
        <Copy />{copied ? "Copied" : "Copy link"}
      </Button>
    </div>
  );
}

function CreateUserDialog({ departments, onCreated }: { departments: Department[]; onCreated: () => void }) {
  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState<StaffRole>("official");
  const [departmentId, setDepartmentId] = useState("");
  const [result, setResult] = useState<ProvisionResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function reset(value: boolean) {
    setOpen(value);
    if (!value) {
      setResult(null);
      setError(null);
      setEmail("");
      setName("");
      setDepartmentId("");
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setResult(await adminService.createUser({
        email, display_name: name, role, department_id: role === "admin" ? null : departmentId || null,
      }));
      onCreated();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Button onClick={() => setOpen(true)}><Plus />Provision staff account</Button>
      <Dialog open={open} onOpenChange={reset}>
        <DialogContent title={result ? "Account provisioned" : "Provision staff account"}
          description={result ? undefined : "The person sets their own password through a single-use activation link."}>
          {result ? <ActivationLink result={result} /> : (
            <form className="space-y-4" onSubmit={submit} noValidate>
              <div className="space-y-2"><Label htmlFor="u-email">Email</Label>
                <Input id="u-email" type="email" placeholder="official@example.org" value={email} onChange={(e) => setEmail(e.target.value)} /></div>
              <div className="space-y-2"><Label htmlFor="u-name">Display name</Label>
                <Input id="u-name" maxLength={100} value={name} onChange={(e) => setName(e.target.value)} /></div>
              <div className="space-y-2"><Label htmlFor="u-role">Role</Label>
                <Select id="u-role" value={role} onChange={(e) => setRole(e.target.value as StaffRole)}>
                  <option value="official">Department official</option>
                  <option value="supervisor">Supervisor</option>
                  <option value="admin">Administrator</option>
                </Select></div>
              {role !== "admin" ? (
                <div className="space-y-2"><Label htmlFor="u-dept">Department</Label>
                  <Select id="u-dept" value={departmentId} onChange={(e) => setDepartmentId(e.target.value)}>
                    <option value="">Select a department</option>
                    {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
                  </Select></div>
              ) : null}
              {error ? <InlineAlert>{error}</InlineAlert> : null}
              <Button type="submit" className="w-full" disabled={busy || !email || !name || (role !== "admin" && !departmentId)}>
                {busy ? <Loader2 className="animate-spin" /> : null}Create and issue activation link
              </Button>
            </form>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}

/** Screen 31 with backlog correction: horizontally scrollable table. */
export function AdminUsers() {
  const { user: me } = useAuth();
  const [filters, setFilters] = useState<UserFilters>({ role: "", is_active: "", q: "", page: 1, page_size: 20 });
  const [data, setData] = useState<UserList | null>(null);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [reissued, setReissued] = useState<ProvisionResult | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setData(await adminService.listUsers(filters));
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }, [filters]);

  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => {
    adminService.departments().then(setDepartments).catch(() => setDepartments([]));
  }, []);

  async function act(target: User, action: "deactivate" | "reactivate" | "reissue") {
    const verbs = { deactivate: "Deactivate", reactivate: "Reactivate", reissue: "Reissue the activation link for" };
    if (!window.confirm(`${verbs[action]} ${target.display_name}?`)) return;
    setActionError(null);
    try {
      if (action === "reissue") setReissued(await adminService.reissue(target.id));
      else await adminService[action](target.id);
      await load();
    } catch (caught) {
      setActionError(errorMessage(caught));
    }
  }

  const pages = data ? Math.max(1, Math.ceil(data.total / (filters.page_size ?? 20))) : 1;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-3xl font-bold">Users</h1>
        <CreateUserDialog departments={departments} onCreated={load} />
      </div>
      <form className="grid gap-3 sm:grid-cols-[1fr_auto_auto]" onSubmit={(e) => e.preventDefault()} role="search">
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-3.5 size-4 text-muted-foreground" aria-hidden="true" />
          <Input aria-label="Search by name or email" className="pl-9" placeholder="Search name or email" value={filters.q}
            onChange={(e) => setFilters({ ...filters, q: e.target.value, page: 1 })} />
        </div>
        <Select aria-label="Role" value={filters.role} onChange={(e) => setFilters({ ...filters, role: e.target.value as Role | "", page: 1 })}>
          <option value="">All roles</option>
          {(Object.keys(ROLE_LABELS) as Role[]).map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
        </Select>
        <Select aria-label="Status" value={filters.is_active} onChange={(e) => setFilters({ ...filters, is_active: e.target.value as UserFilters["is_active"], page: 1 })}>
          <option value="">Any status</option>
          <option value="true">Active</option>
          <option value="false">Inactive</option>
        </Select>
      </form>
      {actionError ? <InlineAlert>{actionError}</InlineAlert> : null}
      {error ? <ErrorState message={error} onRetry={load} /> : !data ? <LoadingScreen label="Loading users" /> : data.items.length === 0 ? (
        <EmptyState title="No matching accounts">Change the filters or provision a staff account.</EmptyState>
      ) : (
        <div className="overflow-x-auto rounded-lg border">
          <table className="w-full min-w-[820px] text-left text-sm">
            <thead className="bg-muted/60 text-xs uppercase tracking-wider text-muted-foreground">
              <tr>{["Name", "Role", "Department", "Status", "Created", "Actions"].map((h) => <th key={h} scope="col" className="px-4 py-3 font-semibold">{h}</th>)}</tr>
            </thead>
            <tbody>
              {data.items.map((u) => (
                <tr key={u.id} className="border-t">
                  <td className="px-4 py-3"><p className="font-semibold">{u.display_name}</p><p className="text-xs text-muted-foreground">{u.email}</p></td>
                  <td className="px-4 py-3">{ROLE_LABELS[u.role]}</td>
                  <td className="px-4 py-3">{u.department_name ?? "—"}</td>
                  <td className="px-4 py-3">
                    {u.activation_pending ? <Badge tone="warning">Awaiting activation</Badge> : u.is_active ? <Badge tone="success">Active</Badge> : <Badge tone="critical">Deactivated</Badge>}
                  </td>
                  <td className="px-4 py-3 text-muted-foreground">{new Date(u.created_at).toLocaleDateString()}</td>
                  <td className="px-4 py-3">
                    <div className="flex gap-2">
                      {u.activation_pending ? <Button size="sm" variant="outline" onClick={() => act(u, "reissue")}>Reissue link</Button>
                        : u.is_active ? <Button size="sm" variant="outline" disabled={u.id === me?.id} onClick={() => act(u, "deactivate")}>Deactivate</Button>
                          : <Button size="sm" variant="outline" onClick={() => act(u, "reactivate")}>Reactivate</Button>}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && data.total > 0 ? (
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>{data.total} account{data.total === 1 ? "" : "s"} · page {filters.page} of {pages}</span>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" disabled={(filters.page ?? 1) <= 1} onClick={() => setFilters({ ...filters, page: (filters.page ?? 1) - 1 })}>Previous</Button>
            <Button size="sm" variant="outline" disabled={(filters.page ?? 1) >= pages} onClick={() => setFilters({ ...filters, page: (filters.page ?? 1) + 1 })}>Next</Button>
          </div>
        </div>
      ) : null}
      <Dialog open={reissued !== null} onOpenChange={(open) => !open && setReissued(null)}>
        {reissued ? <DialogContent title="New activation link"><ActivationLink result={reissued} /></DialogContent> : null}
      </Dialog>
    </div>
  );
}