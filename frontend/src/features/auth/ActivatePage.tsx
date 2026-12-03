import { Loader2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import { EmptyState, InlineAlert } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { authService } from "@/services/authService";
import { errorMessage, passwordRuleMessages } from "@/utils/messages";

import { PasswordField, PasswordPolicyHint } from "./PasswordField";

/** Reads the activation token from the URL fragment and removes it from the address bar immediately. */
export function readActivationToken(): string | null {
  const match = /(?:^#|&)token=([^&]+)/.exec(window.location.hash);
  if (window.location.hash) window.history.replaceState(null, "", window.location.pathname);
  return match ? decodeURIComponent(match[1]) : null;
}

export function ActivatePage() {
  const navigate = useNavigate();
  const [token] = useState(() => readActivationToken());
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [rules, setRules] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    document.title = "Activate account · CivicStein";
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
      await authService.activate(token as string, password);
      navigate("/login", { replace: true, state: { notice: "Account activated. Sign in with your new password." } });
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