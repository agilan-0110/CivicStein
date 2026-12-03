import { Loader2, Search } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { InlineAlert } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

import { ComplaintTracker, useComplaint } from "./ComplaintTracker";

/** Guest tracking (Screen 11). The credential is typed in and kept in memory only. */
export function TrackPage() {
  const [params] = useSearchParams();
  const [reference, setReference] = useState(params.get("ref") ?? "");
  const [credential, setCredential] = useState("");
  const [query, setQuery] = useState<{ reference: string; credential: string } | null>(null);
  const { complaint, error, loading } = useComplaint(query?.reference ?? null, query?.credential);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (reference.trim() && credential.trim()) setQuery({ reference: reference.trim().toUpperCase(), credential: credential.trim() });
  }

  return (
    <div className="container max-w-2xl space-y-6 py-8">
      <div>
        <h1 className="text-3xl font-bold">Track a guest report</h1>
        <p className="mt-1 text-sm text-muted-foreground">Enter the reference and the private tracking credential you saved when you reported. A reference alone does not reveal anything.</p>
      </div>
      <form onSubmit={submit} className="space-y-4 rounded-lg border bg-card p-5" noValidate>
        <div className="space-y-2"><Label htmlFor="ref">Reference</Label><Input id="ref" placeholder="CS-2026-XXXXXXXX" value={reference} onChange={(e) => setReference(e.target.value)} autoComplete="off" /></div>
        <div className="space-y-2"><Label htmlFor="credential">Tracking credential</Label><Input id="credential" type="password" autoComplete="off" value={credential} onChange={(e) => setCredential(e.target.value)} /></div>
        <Button type="submit" className="w-full" disabled={loading}>{loading ? <Loader2 className="animate-spin" /> : <Search />}Track report</Button>
        <p className="text-xs text-muted-foreground">Lost the credential? It cannot be recovered or reissued, because only a one-way digest is stored. You can submit a new report, or <Link to="/register" className="underline">create an account</Link> for history in future reports.</p>
      </form>
      {error && query ? <InlineAlert>{error === "The requested resource was not found." ? "No report matches this reference and credential." : error}</InlineAlert> : null}
      {complaint && query ? <ComplaintTracker complaint={complaint} guestCredential={query.credential} /> : null}
    </div>
  );
}
