import { ArrowRight, Loader2, Search, ShieldCheck, Zap } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";

import { InlineAlert, UpcomingTag } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { errorMessage } from "@/utils/messages";

import { useAuth } from "./AuthContext";
import { PasswordField } from "./PasswordField";
import { homeFor, safeReturnTo } from "./routeGuard";

/** Screen 03 with backlog corrections: neutral placeholders and a single guest block. */
export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const location = useLocation();
  const notice = (location.state as { notice?: string } | null)?.notice;
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!email.trim() || !password) {
      setError("Enter your email and password.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const user = await login(email, password);
      setPassword("");
      navigate(safeReturnTo(params.get("returnTo")) ?? homeFor(user.role), { replace: true });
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
          <p className="text-xs font-semibold uppercase tracking-[0.2em] text-muted-foreground">Prototype sandbox · Secure sign-in</p>
          <h1 className="mt-3 text-3xl font-bold">Sign in to CivicStein</h1>
          <p className="mt-2 text-sm text-muted-foreground">Citizens and administrator-provisioned officials use the same sign-in.</p>
        </div>
        <div className="space-y-6 rounded-lg border bg-card p-6 sm:p-8">
          {notice ? <InlineAlert tone="success">{notice}</InlineAlert> : null}
          <form className="space-y-4" onSubmit={submit} noValidate>
            <div className="space-y-2">
              <Label htmlFor="email">Email</Label>
              <Input id="email" type="email" autoComplete="username" inputMode="email" value={email}
                placeholder="official@example.org or citizen@example.com" onChange={(e) => setEmail(e.target.value)} required />
            </div>
            <div className="space-y-2">
              <Label htmlFor="password">Password</Label>
              <PasswordField id="password" autoComplete="current-password" value={password}
                onChange={(e) => setPassword(e.target.value)} required />
            </div>
            {error ? <InlineAlert>{error}</InlineAlert> : null}
            <Button type="submit" size="lg" className="w-full" disabled={busy}>
              {busy ? <Loader2 className="animate-spin" /> : null}Sign in<ArrowRight />
            </Button>
          </form>
          <p className="text-center text-sm text-muted-foreground">
            New citizen? <Link to="/register" className="font-semibold text-foreground underline-offset-4 hover:underline">Create an account</Link>
          </p>
          <div className="flex items-center gap-3 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            <span className="h-px flex-1 bg-border" />Or continue without an account<span className="h-px flex-1 bg-border" />
          </div>
          <div className="space-y-3">
            <div aria-disabled="true" className="flex items-center gap-3 rounded-md border p-3 opacity-80">
              <Zap className="size-5 shrink-0" aria-hidden="true" />
              <div className="flex-1"><p className="font-semibold">Report an issue as a guest</p><p className="text-xs text-muted-foreground">No account needed</p></div>
              <UpcomingTag />
            </div>
            <div aria-disabled="true" className="flex items-center gap-3 rounded-md border p-3 opacity-80">
              <Search className="size-5 shrink-0" aria-hidden="true" />
              <div className="flex-1"><p className="font-semibold">Track a guest report</p><p className="text-xs text-muted-foreground">Ticket reference plus private tracking credential</p></div>
              <UpcomingTag />
            </div>
            <p className="flex gap-2 text-xs text-muted-foreground">
              <ShieldCheck className="size-4 shrink-0" aria-hidden="true" />
              Guest tracking will use a private 256-bit credential that is sent securely and never placed in a URL.
              A ticket number alone never grants access.
            </p>
          </div>
        </div>
        <p className="text-center text-xs text-muted-foreground">
          Officials, supervisors and administrators are provisioned by an administrator and cannot self-register.
        </p>
      </div>
    </div>
  );
}