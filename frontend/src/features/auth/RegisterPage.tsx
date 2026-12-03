import { Loader2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { InlineAlert } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { authService } from "@/services/authService";
import type { Language } from "@/types";
import { errorMessage, passwordRuleMessages } from "@/utils/messages";

import { PasswordField, PasswordPolicyHint } from "./PasswordField";

/** Screen 04: citizen self-registration (citizen role only). */
export function RegisterPage() {
  const navigate = useNavigate();
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [language, setLanguage] = useState<Language>("en");
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [rules, setRules] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setRules([]);
    if (!displayName.trim() || !email.trim()) return setError("Enter your name and email.");
    if (password.length < 12) return setRules(["Use at least 12 characters."]);
    if (!consent) return setError("Please accept the prototype terms to continue.");
    setBusy(true);
    setError(null);
    try {
      await authService.register({ email, password, display_name: displayName, preferred_language: language, accept_terms: true });
      navigate("/login", { replace: true, state: { notice: "Account created. Sign in to continue." } });
    } catch (caught) {
      const ruleMessages = passwordRuleMessages(caught);
      if (ruleMessages.length) setRules(ruleMessages);
      else setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="container flex justify-center py-10">
      <div className="w-full max-w-md space-y-6">
        <div>
          <h1 className="text-3xl font-bold">Create a citizen account</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            Track your reports, receive updates and add evidence to your own complaints.
          </p>
        </div>
        <form className="space-y-4 rounded-lg border bg-card p-6" onSubmit={submit} noValidate>
          <div className="space-y-2">
            <Label htmlFor="display_name">Your name</Label>
            <Input id="display_name" autoComplete="name" maxLength={100} value={displayName} onChange={(e) => setDisplayName(e.target.value)} required />
          </div>
          <div className="space-y-2">
            <Label htmlFor="email">Email</Label>
            <Input id="email" type="email" autoComplete="email" inputMode="email" placeholder="citizen@example.com" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </div>
          <div className="space-y-2">
            <Label htmlFor="password">Password</Label>
            <PasswordField id="password" autoComplete="new-password" aria-describedby="password-hint" aria-invalid={rules.length > 0}
              value={password} onChange={(e) => setPassword(e.target.value)} required />
            <PasswordPolicyHint id="password-hint" />
            {rules.length ? <ul className="list-disc space-y-1 pl-5 text-sm text-critical" role="alert">{rules.map((rule) => <li key={rule}>{rule}</li>)}</ul> : null}
          </div>
          <div className="space-y-2">
            <Label htmlFor="language">Preferred language</Label>
            <Select id="language" value={language} onChange={(e) => setLanguage(e.target.value as Language)}>
              <option value="en">English</option>
              <option value="ta" lang="ta">தமிழ் (Tamil)</option>
            </Select>
          </div>
          <label className="flex items-start gap-3 text-sm">
            <input type="checkbox" className="mt-1 size-4 accent-[#171A1F]" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            <span>I understand CivicStein is a prototype simulation, not an official or emergency service, and I will submit only safe, consented information.</span>
          </label>
          {error ? <InlineAlert>{error}</InlineAlert> : null}
          <Button type="submit" size="lg" className="w-full" disabled={busy}>{busy ? <Loader2 className="animate-spin" /> : null}Create account</Button>
          <p className="text-center text-sm text-muted-foreground">
            Already registered? <Link to="/login" className="font-semibold text-foreground underline-offset-4 hover:underline">Sign in</Link>
          </p>
        </form>
      </div>
    </div>
  );
}