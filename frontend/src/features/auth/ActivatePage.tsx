import { Loader2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import { EmptyState, InlineAlert } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { authService } from "@/services/authService";
import { errorMessage, passwordRuleMessages } from "@/utils/messages";

import { PasswordField, PasswordPolicyHint } from "./PasswordField";
import { PORTALS } from "./routeGuard";

/** Pure: extracts the activation token from a URL fragment such as "#token=...". */
export function parseActivationToken(hash: string): string | null {
  const match = /(?:^#|&)token=([^&]+)/.exec(hash);
  if (!match) return null;
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return null;
  }
}

export function ActivatePage() {
  const navigate = useNavigate();
  // Read once into component memory. The initializer has no side effects, so
  // React StrictMode calling it twice is harmless. The token is never stored
  // in localStorage, sessionStorage or any other browser storage.
  const [token] = useState(() => parseActivationToken(window.location.hash));
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [rules, setRules] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    document.title = "Activate account · CivicStein";
    // Remove the token from the address bar and history entry once it is in memory.
    // Repeating this (StrictMode re-runs effects) is a no-op.
    if (window.location.hash) {
      window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
    }
  }, []);

  if (!token) {
    return (
      <div className="container py-16">
        <EmptyState title="Activation link not found">Open the complete activation link your administrator shared with you, or ask them to issue a new one.</EmptyState>
      </div>
    );
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setRules([]);
    setError(null);
    if (password !== confirm) return setError("The passwords do not match.");
    setBusy(true);
    try {
      // The server reports which portal serves this account, based on its stored role.
      const { portal } = await authService.activate(token as string, password);
      navigate(PORTALS[portal].loginPath, { replace: true, state: { notice: "Account activated. Sign in with your new password." } });
    } catch (caught) {
      const ruleMessages = passwordRuleMessages(caught);
      if (ruleMessages.length) setRules(ruleMessages);
      else setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="container flex justify-center py-12">
      <form className="w-full max-w-md space-y-4 rounded-lg border bg-card p-6" onSubmit={submit} noValidate>
        <h1 className="text-2xl font-bold">Activate your account</h1>
        <p className="text-sm text-muted-foreground">Choose a password to finish setting up your staff account.</p>
        <div className="space-y-2">
          <Label htmlFor="password">New password</Label>
          <PasswordField id="password" autoComplete="new-password" aria-describedby="hint" value={password} onChange={(e) => setPassword(e.target.value)} />
          <PasswordPolicyHint id="hint" />
        </div>
        <div className="space-y-2">
          <Label htmlFor="confirm">Repeat password</Label>
          <PasswordField id="confirm" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        </div>
        {rules.length ? <ul className="list-disc pl-5 text-sm text-critical" role="alert">{rules.map((rule) => <li key={rule}>{rule}</li>)}</ul> : null}
        {error ? <InlineAlert>{error}</InlineAlert> : null}
        <Button type="submit" className="w-full" disabled={busy}>{busy ? <Loader2 className="animate-spin" /> : null}Activate account</Button>
      </form>
    </div>
  );
}