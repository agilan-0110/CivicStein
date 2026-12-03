import { Loader2, LogOut } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import { InlineAlert } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { Input, Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/features/auth/AuthContext";
import { PasswordField, PasswordPolicyHint } from "@/features/auth/PasswordField";
import { authService } from "@/services/authService";
import type { Language } from "@/types";
import { errorMessage, passwordRuleMessages, ROLE_LABELS } from "@/utils/messages";

function ChangePasswordDialog() {
  const [open, setOpen] = useState(false);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [rules, setRules] = useState<string[]>([]);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setRules([]);
    try {
      await authService.changePassword(current, next);
      setDone(true);
      setCurrent("");
      setNext("");
    } catch (caught) {
      const messages = passwordRuleMessages(caught);
      if (messages.length) setRules(messages);
      else setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(value) => { setOpen(value); if (!value) setDone(false); }}>
      <DialogTrigger asChild><Button variant="outline">Change password</Button></DialogTrigger>
      <DialogContent title="Change password" description="Other signed-in devices will be signed out. This device stays signed in.">
        {done ? (
          <InlineAlert tone="success">Your password was changed.</InlineAlert>
        ) : (
          <form className="space-y-4" onSubmit={submit} noValidate>
            <div className="space-y-2">
              <Label htmlFor="current">Current password</Label>
              <PasswordField id="current" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
            </div>
            <div className="space-y-2">
              <Label htmlFor="new">New password</Label>
              <PasswordField id="new" autoComplete="new-password" aria-describedby="new-hint" value={next} onChange={(e) => setNext(e.target.value)} />
              <PasswordPolicyHint id="new-hint" />
            </div>
            {rules.length ? <ul className="list-disc pl-5 text-sm text-critical" role="alert">{rules.map((r) => <li key={r}>{r}</li>)}</ul> : null}
            {error ? <InlineAlert>{error}</InlineAlert> : null}
            <Button type="submit" className="w-full" disabled={busy}>{busy ? <Loader2 className="animate-spin" /> : null}Update password</Button>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** Screen 13: profile, preferences, password and sign out. */
export function CitizenProfile() {
  const { user, setUser, logout } = useAuth();
  const navigate = useNavigate();
  const [name, setName] = useState(user?.display_name ?? "");
  const [language, setLanguage] = useState<Language>(user?.preferred_language ?? "en");
  const [message, setMessage] = useState<{ tone: "success" | "critical"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  if (!user) return null;

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      setUser(await authService.updateProfile({ display_name: name, preferred_language: language }));
      setMessage({ tone: "success", text: "Profile saved." });
    } catch (caught) {
      setMessage({ tone: "critical", text: errorMessage(caught) });
    } finally {
      setBusy(false);
    }
  }

  async function signOut() {
    await logout();
    navigate("/login", { replace: true });
  }

  return (
    <div className="space-y-5">
      <h1 className="text-3xl font-bold">Profile</h1>
      <Card>
        <CardHeader>
          <CardTitle>{user.display_name}</CardTitle>
          <CardDescription>{user.email} · {ROLE_LABELS[user.role]}</CardDescription>
        </CardHeader>
        <CardContent>
          <form className="space-y-4" onSubmit={save}>
            <div className="space-y-2">
              <Label htmlFor="name">Display name</Label>
              <Input id="name" maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div className="space-y-2">
              <Label htmlFor="lang">Preferred language</Label>
              <Select id="lang" value={language} onChange={(e) => setLanguage(e.target.value as Language)}>
                <option value="en">English</option>
                <option value="ta" lang="ta">தமிழ் (Tamil)</option>
              </Select>
            </div>
            {message ? <InlineAlert tone={message.tone}>{message.text}</InlineAlert> : null}
            <Button type="submit" disabled={busy || !name.trim()}>{busy ? <Loader2 className="animate-spin" /> : null}Save changes</Button>
          </form>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Security</CardTitle>
          <CardDescription>Your session is kept in a secure cookie. Signing out ends it on this device.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-wrap gap-3">
          <ChangePasswordDialog />
          <Button variant="destructive" onClick={signOut}><LogOut />Sign out</Button>
        </CardContent>
      </Card>
    </div>
  );
}