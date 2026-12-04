import { ArrowRight, Building2, Loader2, Search, ShieldCheck, Zap } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from "react-router-dom";

import { InlineAlert } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { Portal } from "@/types";
import { errorMessage } from "@/utils/messages";

import { useAuth } from "./AuthContext";
import { PasswordField } from "./PasswordField";
import { PORTALS, safeReturnTo } from "./routeGuard";

interface PortalCopy {
  eyebrow: string;
  title: string;
  subtitle: string;
  placeholder: string;
  button: string;
}

const COPY: Record<Portal, PortalCopy> = {
  citizen: {
    eyebrow: "Citizen portal",
    title: "Sign in to CivicStein",
    subtitle: "Track your reports and receive updates.",
    placeholder: "citizen@example.com",
    button: "Sign in",
  },
  department: {
    eyebrow: "Department portal",
    title: "Department sign-in",
    subtitle: "For department officials and supervisors. Accounts are provisioned by an administrator.",
    placeholder: "official@example.org",
    button: "Sign in to Command Center",
  },
  admin: {
    eyebrow: "Administration",
    title: "Administrator sign-in",
    subtitle: "Restricted to CivicStein administrators. Every privileged action is audited.",
    placeholder: "admin@example.org",
    button: "Sign in to Administration",
  },
};

/** Shared sign-in form. The backend accepts only this portal's roles. */
function PortalLoginForm({ portal, children }: { portal: Portal; children?: ReactNode }) {
  const { login, status, user } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const location = useLocation();
  const navState = location.state as { notice?: string; email?: string } | null;
  const notice = navState?.notice;
  const copy = COPY[portal];
  // In-app navigation (for example the Demo Access page) may suggest an email. History state cannot be set by a URL.
  const [email, setEmail] = useState(() => (typeof navState?.email === "string" ? navState.email.slice(0, 320) : ""));
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Already signed in with a role this portal serves: go straight to the workspace.
  if (status === "authenticated" && user && PORTALS[portal].roles.includes(user.role)) {
    return <Navigate to={PORTALS[portal].area} replace />;
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!email.trim() || !password) {
      setError("Enter your email and password.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await login(email, password, portal);
      setPassword("");
      navigate(safeReturnTo(params.get("returnTo"), portal) ?? PORTALS[portal].area, { replace: true });
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="container flex justify-center py-10 sm:py-16">
      <div className="w-full max-w-md space-y-6">
        <div className="text-center">
          <p className="text-xs font-semibold uppercase tracking-[0.2em] text-muted-foreground">{copy.eyebrow} · Prototype sandbox</p>
          <h1 className="mt-3 text-3xl font-bold">{copy.title}</h1>
          <p className="mt-2 text-sm text-muted-foreground">{copy.subtitle}</p>
        </div>
        <div className="space-y-6 rounded-lg border bg-card p-6 sm:p-8">
          {notice ? <InlineAlert tone="success">{notice}</InlineAlert> : null}
          <form className="space-y-4" onSubmit={submit} noValidate aria-label={copy.title}>
            <div className="space-y-2">
              <Label htmlFor="email">Email</Label>
              <Input id="email" type="email" autoComplete="username" inputMode="email" value={email}
                placeholder={copy.placeholder} onChange={(e) => setEmail(e.target.value)} required />
            </div>
            <div className="space-y-2">
              <Label htmlFor="password">Password</Label>
              <PasswordField id="password" autoComplete="current-password" value={password}
                onChange={(e) => setPassword(e.target.value)} required />
            </div>
            {error ? <InlineAlert>{error}</InlineAlert> : null}
            <Button type="submit" size="lg" className="w-full" disabled={busy}>
              {busy ? <Loader2 className="animate-spin" /> : null}{copy.button}<ArrowRight />
            </Button>
          </form>
          {children}
        </div>
      </div>
    </div>
  );
}

/** /login: light-first citizen portal with registration and guest options. */
export function CitizenLoginPage() {
  return (
    <PortalLoginForm portal="citizen">
      <p className="text-center text-sm text-muted-foreground">
        New citizen? <Link to="/register" className="font-semibold text-foreground underline-offset-4 hover:underline">Create an account</Link>
      </p>
      <div className="flex items-center gap-3 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
        <span className="h-px flex-1 bg-border" />Or continue without an account<span className="h-px flex-1 bg-border" />
      </div>
      <div className="space-y-3">
        <Link to="/report" className="flex items-center gap-3 rounded-md border p-3 hover:border-primary">
          <Zap className="size-5 shrink-0" aria-hidden="true" />
          <div className="flex-1"><p className="font-semibold">Report an issue as a guest</p><p className="text-xs text-muted-foreground">No account needed</p></div>
          <ArrowRight className="size-4" aria-hidden="true" />
        </Link>
        <Link to="/track" className="flex items-center gap-3 rounded-md border p-3 hover:border-primary">
          <Search className="size-5 shrink-0" aria-hidden="true" />
          <div className="flex-1"><p className="font-semibold">Track a guest report</p><p className="text-xs text-muted-foreground">Ticket reference plus private tracking credential</p></div>
          <ArrowRight className="size-4" aria-hidden="true" />
        </Link>
        <p className="flex gap-2 text-xs text-muted-foreground">
          <ShieldCheck className="size-4 shrink-0" aria-hidden="true" />
          Guest tracking uses a private 256-bit credential that is sent securely and never placed in a URL.
          A ticket number alone never grants access.
        </p>
      </div>
      <p className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1 border-t pt-4 text-xs text-muted-foreground">
        <span>Staff?</span>
        <Link to="/official/login" className="font-semibold text-foreground underline-offset-4 hover:underline">Department login</Link>
        <Link to="/admin/login" className="font-semibold text-foreground underline-offset-4 hover:underline">Admin login</Link>
      </p>
    </PortalLoginForm>
  );
}

/** /official/login: dark department portal. No public registration. */
export function DepartmentLoginPage() {
  return (
    <PortalLoginForm portal="department">
      <p className="flex gap-2 text-xs text-muted-foreground">
        <Building2 className="size-4 shrink-0" aria-hidden="true" />
        New staff member? Use the single-use activation link your administrator shared with you. Accounts cannot be self-registered.
      </p>
    </PortalLoginForm>
  );
}

/** /admin/login: dark administrator portal. No registration or guest options. */
export function AdminLoginPage() {
  return (
    <PortalLoginForm portal="admin">
      <p className="flex gap-2 text-xs text-muted-foreground">
        <ShieldCheck className="size-4 shrink-0" aria-hidden="true" />
        Administrator accounts are created only by an existing administrator or the local bootstrap script.
      </p>
    </PortalLoginForm>
  );
}