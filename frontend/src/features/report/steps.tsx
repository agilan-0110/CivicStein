import { AlertTriangle, ArrowRight, Check, Copy, Loader2, LocateFixed, MapPin, ShieldCheck } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";

import { LiveCamera } from "@/components/media/LiveCamera";
import { VoiceRecorder } from "@/components/media/VoiceRecorder";
import { InlineAlert, SafetyNotice } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/features/auth/AuthContext";
import { complaintsService } from "@/services/complaintsService";
import { errorMessage } from "@/utils/messages";

import { buildReportForm, needsSafetyReason, useReportDraft, type ReportLanguage } from "./ReportDraft";

// Leaflet is loaded only when the reporter reaches the location step.
const LocationMap = lazy(() => import("./LocationMap"));

const SAFETY_REASONS = [
  "Approaching the hazard to take a photo is unsafe",
  "Live wires or electrical danger nearby",
  "Flooding or deep water",
  "Heavy traffic",
  "Camera or location unavailable on my device",
  "It is dark or visibility is poor",
];

function Continue({ to, disabled, label }: { to: string; disabled?: boolean; label: string }) {
  const navigate = useNavigate();
  return <Button size="lg" className="w-full" disabled={disabled} onClick={() => navigate(to)}>{label}<ArrowRight /></Button>;
}

function SafetyException() {
  const { draft, update } = useReportDraft();
  return (
    <div className="space-y-2 rounded-lg border border-warning/40 bg-warning/10 p-4">
      <Label htmlFor="safety">Safety exception</Label>
      <p className="text-xs text-muted-foreground">If capturing evidence or location is unsafe or impossible, tell us why. Your report is still accepted.</p>
      <Select id="safety" value={SAFETY_REASONS.includes(draft.safetyReason) || !draft.safetyReason ? draft.safetyReason : "other"}
        onChange={(e) => update({ safetyReason: e.target.value === "other" ? "Other: " : e.target.value })}>
        <option value="">No exception needed</option>
        {SAFETY_REASONS.map((reason) => <option key={reason} value={reason}>{reason}</option>)}
        <option value="other">Other reason…</option>
      </Select>
      {draft.safetyReason && !SAFETY_REASONS.includes(draft.safetyReason) ? (
        <Input aria-label="Describe the safety reason" maxLength={300} value={draft.safetyReason} onChange={(e) => update({ safetyReason: e.target.value })} />
      ) : null}
    </div>
  );
}

/** Screen 06: describe the issue by text and/or voice. No department selection. */
export function DescribeStep() {
  const { draft, update } = useReportDraft();
  const ready = draft.description.trim().length >= 3 || draft.audio !== null;
  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-2xl font-bold">What is the problem?</h2>
        <p className="mt-1 text-sm text-muted-foreground">Describe it in your own words. You do not need to know which department handles it.</p>
      </div>
      <div className="space-y-2">
        <Label htmlFor="language">Language</Label>
        <Select id="language" value={draft.language} onChange={(e) => update({ language: e.target.value as ReportLanguage })}>
          <option value="auto">Detect automatically</option>
          <option value="en">English</option>
          <option value="ta" lang="ta">தமிழ் (Tamil)</option>
        </Select>
      </div>
      <div className="space-y-2">
        <Label htmlFor="description">Description</Label>
        <textarea id="description" lang={draft.language === "ta" ? "ta" : undefined} rows={5} maxLength={4000}
          className="w-full rounded-md border border-input bg-card p-3 text-base"
          placeholder="For example: water is leaking from a pipe next to the bus stop since this morning."
          value={draft.description} onChange={(e) => update({ description: e.target.value })} />
      </div>
      <VoiceRecorder audio={draft.audio} onChange={(audio) => update({ audio })} />
      <SafetyNotice />
      <Continue to="/report/evidence" disabled={!ready} label="Continue to Evidence" />
      {!ready ? <p className="text-center text-xs text-muted-foreground">Add a description or a voice recording to continue.</p> : null}
    </div>
  );
}

/** Screen 07: live camera evidence with a safety exception path. */
export function EvidenceStep() {
  const { draft, update } = useReportDraft();
  if (!draft.description.trim() && !draft.audio) return <Navigate to="/report" replace />;
  const ready = draft.photo !== null || draft.safetyReason.trim().length > 0;
  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-2xl font-bold">Capture evidence</h2>
        <p className="mt-1 text-sm text-muted-foreground">Stay where you are safe. Never approach wires, open pits, floods or traffic for a photo.</p>
      </div>
      <LiveCamera photo={draft.photo} onCapture={(photo, at) => update({ photo, photoCapturedAt: at })}
        onClear={() => update({ photo: null, photoCapturedAt: null })} />
      {!draft.photo ? <SafetyException /> : null}
      <Continue to="/report/location" disabled={!ready} label="Continue to Location" />
    </div>
  );
}

/** Screen 08: device location, accuracy, landmark and citizen-selected location. */
export function LocationStep() {
  const { draft, update } = useReportDraft();
  const [state, setState] = useState<"idle" | "locating" | "denied" | "unavailable">("idle");
  const [elsewhere, setElsewhere] = useState(draft.manual !== null);
  const [manualLat, setManualLat] = useState(draft.manual ? String(draft.manual.latitude) : "");
  const [manualLng, setManualLng] = useState(draft.manual ? String(draft.manual.longitude) : "");
  if (!draft.description.trim() && !draft.audio) return <Navigate to="/report" replace />;

  function locate() {
    if (!navigator.geolocation) return setState("unavailable");
    setState("locating");
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        update({ device: { latitude: pos.coords.latitude, longitude: pos.coords.longitude, accuracy: Math.round(pos.coords.accuracy), capturedAt: new Date(pos.timestamp).toISOString() } });
        setState("idle");
      },
      (err) => setState(err.code === err.PERMISSION_DENIED ? "denied" : "unavailable"),
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 },
    );
  }

  function setManual(lat: string, lng: string) {
    setManualLat(lat);
    setManualLng(lng);
    const latitude = Number.parseFloat(lat);
    const longitude = Number.parseFloat(lng);
    const valid = Number.isFinite(latitude) && Number.isFinite(longitude) && Math.abs(latitude) <= 90 && Math.abs(longitude) <= 180;
    update({ manual: valid ? { latitude, longitude } : null });
  }

  const hasPosition = (elsewhere ? draft.manual : draft.device) !== null;
  const ready = hasPosition || draft.safetyReason.trim().length > 0;
  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-2xl font-bold">Confirm location</h2>
        <p className="mt-1 text-sm text-muted-foreground">Your device location helps crews find the problem. Precise locations are never shown publicly.</p>
      </div>
      <div className="space-y-3 rounded-lg border bg-card p-4">
        {draft.device ? (
          <p className="flex items-start gap-2 text-sm"><LocateFixed className="mt-0.5 size-4 shrink-0" />
            <span>{draft.device.latitude.toFixed(5)}, {draft.device.longitude.toFixed(5)} · accuracy about {draft.device.accuracy} m
              {draft.device.accuracy > 100 ? <span className="block text-warning">Accuracy is low. Move into the open or add a landmark.</span> : null}</span></p>
        ) : <p className="text-sm text-muted-foreground">Location not captured yet.</p>}
        {state === "denied" ? <p role="alert" className="text-sm">Location permission was denied. Tap the map below, enter the coordinates or use a safety exception.</p> : null}
        {state === "unavailable" ? <p role="alert" className="text-sm">Location is unavailable right now. Try again, tap the map below, enter the coordinates or use a safety exception.</p> : null}
        <Button variant="secondary" className="w-full" onClick={locate} disabled={state === "locating"}>
          {state === "locating" ? <Loader2 className="animate-spin" /> : <LocateFixed />}{draft.device ? "Update my location" : "Use my current location"}
        </Button>
      </div>
      <div className="space-y-2">
        <Suspense fallback={<div className="flex h-64 items-center justify-center rounded-lg border bg-muted text-sm text-muted-foreground">Loading map…</div>}>
          <LocationMap
            device={draft.device ? { latitude: draft.device.latitude, longitude: draft.device.longitude } : null}
            accuracy={draft.device?.accuracy ?? null}
            pin={elsewhere ? draft.manual : null}
            onPick={(point) => { setElsewhere(true); setManual(String(point.latitude), String(point.longitude)); }}
          />
        </Suspense>
        <p className="text-xs text-muted-foreground">
          Tap the map to mark where the problem is. You can do this from where you are; never move closer to a hazard.
          The public map shows only an approximate area, never your exact pin.
        </p>
      </div>
      <label className="flex items-start gap-3 text-sm">
        <input type="checkbox" className="mt-1 size-4" checked={elsewhere} onChange={(e) => { setElsewhere(e.target.checked); if (!e.target.checked) update({ manual: null }); }} />
        <span>The problem is at a different place from where I am now.</span>
      </label>
      {elsewhere ? (
        <div className="grid grid-cols-2 gap-3">
          <div className="space-y-1"><Label htmlFor="mlat">Latitude</Label><Input id="mlat" inputMode="decimal" value={manualLat} onChange={(e) => setManual(e.target.value, manualLng)} placeholder="13.0827" /></div>
          <div className="space-y-1"><Label htmlFor="mlng">Longitude</Label><Input id="mlng" inputMode="decimal" value={manualLng} onChange={(e) => setManual(manualLat, e.target.value)} placeholder="80.2707" /></div>
        </div>
      ) : null}
      <div className="space-y-2">
        <Label htmlFor="landmark"><MapPin className="mr-1 inline size-4" />Nearby landmark (optional)</Label>
        <Input id="landmark" maxLength={200} value={draft.landmark} onChange={(e) => update({ landmark: e.target.value })} placeholder="For example: opposite the post office" />
      </div>
      {!hasPosition ? <SafetyException /> : null}
      <Continue to="/report/review" disabled={!ready} label="Continue to Review" />
    </div>
  );
}

/** Screen 09: review, consent and submit with upload progress and retry. */
export function ReviewStep() {
  const { draft, update, setResult } = useReportDraft();
  const { user } = useAuth();
  const navigate = useNavigate();
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [photoUrl, setPhotoUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!draft.photo) return;
    const url = URL.createObjectURL(draft.photo);
    setPhotoUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [draft.photo]);
  if (!draft.description.trim() && !draft.audio) return <Navigate to="/report" replace />;

  const isStaff = user !== null && user.role !== "citizen";
  const missingSafety = needsSafetyReason(draft) && !draft.safetyReason.trim();
  const position = draft.manual ?? draft.device;

  async function submit() {
    setError(null);
    setProgress(0);
    try {
      const result = await complaintsService.submit(buildReportForm(draft), user?.role === "citizen", setProgress);
      setResult(result);
      navigate("/report/submitted", { replace: true });
    } catch (caught) {
      setError(errorMessage(caught));
      setProgress(null);
    }
  }

  return (
    <div className="space-y-5">
      <h2 className="text-2xl font-bold">Review and submit</h2>
      <dl className="space-y-3 rounded-lg border bg-card p-4 text-sm">
        <div><dt className="font-semibold">Description</dt><dd lang={draft.language === "ta" ? "ta" : undefined} className="whitespace-pre-wrap text-muted-foreground">{draft.description || "(voice only)"}</dd></div>
        <div><dt className="font-semibold">Voice recording</dt><dd className="text-muted-foreground">{draft.audio ? `Attached (${Math.round(draft.audio.size / 1024)} KB)` : "None"}</dd></div>
        <div><dt className="font-semibold">Photo</dt><dd>{photoUrl ? <img src={photoUrl} alt="Evidence to submit" className="mt-1 max-h-48 rounded-md border" /> : <span className="text-muted-foreground">None</span>}</dd></div>
        <div><dt className="font-semibold">Location</dt><dd className="text-muted-foreground">{position ? `${position.latitude.toFixed(5)}, ${position.longitude.toFixed(5)}${draft.manual ? " (selected by you)" : ` (device, about ${draft.device?.accuracy} m)`}` : "Not provided"}{draft.landmark ? ` · ${draft.landmark}` : ""}</dd></div>
        {draft.safetyReason ? <div><dt className="font-semibold">Safety exception</dt><dd className="text-muted-foreground">{draft.safetyReason}</dd></div> : null}
      </dl>
      <label className="flex items-start gap-3 rounded-lg border p-4 text-sm">
        <input type="checkbox" className="mt-1 size-4" checked={draft.aiConsent} onChange={(e) => update({ aiConsent: e.target.checked })} />
        <span><strong>Optional AI assistance.</strong> I agree that my description, photo and voice may be sent to third-party AI services (Groq and Google Gemini) to suggest a category. AI results are advisory; staff make every decision. Without consent, staff review your report manually.</span>
      </label>
      {isStaff ? <InlineAlert>Staff accounts cannot submit citizen reports. Sign out to report as a guest.</InlineAlert> : null}
      {missingSafety ? <InlineAlert>A photo or location is missing. Go back and choose a safety exception.</InlineAlert> : null}
      {error ? <InlineAlert>{error}</InlineAlert> : null}
      {progress !== null ? (
        <div role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(progress * 100)} aria-label="Upload progress" className="h-2 overflow-hidden rounded-full bg-muted">
          <div className="h-full bg-primary transition-all" style={{ width: `${Math.max(5, progress * 100)}%` }} />
        </div>
      ) : null}
      <Button size="lg" className="w-full" onClick={submit} disabled={progress !== null || isStaff || missingSafety}>
        {progress !== null ? <><Loader2 className="animate-spin" />{progress < 1 ? `Uploading ${Math.round(progress * 100)}%` : "Saving securely…"}</> : error ? "Retry submission" : "Submit report"}
      </Button>
      <p className="flex gap-2 text-xs text-muted-foreground"><ShieldCheck className="size-4 shrink-0" />{user?.role === "citizen" ? "This report will be saved to your account." : "You are reporting as a guest. You will receive a private tracking credential."}</p>
    </div>
  );
}

/** Screen 10: confirmation. The guest credential is shown once and held in memory only. */
export function ConfirmationPage() {
  const { result } = useReportDraft();
  const { user } = useAuth();
  const [copied, setCopied] = useState(false);
  const [saved, setSaved] = useState(false);
  if (!result) return <Navigate to="/report" replace />;
  const guest = result.tracking_credential !== null;
  return (
    <div className="space-y-5">
      <div className="rounded-lg bg-graphite p-6 text-canvas">
        <Check className="size-8 text-lime" aria-hidden="true" />
        <h2 className="mt-3 text-2xl font-bold">Report received</h2>
        <p className="mt-1 text-sm text-[#A4ADB8]">Your report is stored safely. {result.ai_processing === "queued" ? "Advisory AI review runs in the background; you do not need to wait." : "Staff will review it."}</p>
        <p className="mt-4 text-xs uppercase tracking-wider text-[#A4ADB8]">Reference</p>
        <p className="font-heading text-2xl font-bold tracking-wide text-lime" data-testid="complaint-reference">{result.reference}</p>
      </div>
      {guest ? (
        <div className="space-y-3 rounded-lg border border-warning/50 bg-warning/10 p-4">
          <p className="flex items-center gap-2 font-semibold"><AlertTriangle className="size-4 text-warning" />Save your private tracking credential now</p>
          <p className="text-sm">You need the reference and this credential to track the report. It is shown only once and cannot be recovered. Do not share it.</p>
          <code className="block break-all rounded-md border bg-card p-3 text-xs" data-testid="tracking-credential">{result.tracking_credential}</code>
          <Button variant="outline" onClick={async () => { await navigator.clipboard.writeText(result.tracking_credential ?? ""); setCopied(true); }}><Copy />{copied ? "Copied" : "Copy credential"}</Button>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4" checked={saved} onChange={(e) => setSaved(e.target.checked)} />I have saved the credential somewhere safe.</label>
        </div>
      ) : null}
      <div className="grid gap-3">
        {guest ? (
          <Button asChild size="lg" disabled={!saved}><Link to={`/track?ref=${encodeURIComponent(result.reference)}`} aria-disabled={!saved} onClick={(e) => !saved && e.preventDefault()}>Track this report</Link></Button>
        ) : (
          <Button asChild size="lg"><Link to={`/citizen/reports/${encodeURIComponent(result.reference)}`}>View report status</Link></Button>
        )}
        <Button asChild variant="outline"><Link to={user?.role === "citizen" ? "/citizen" : "/"}>Done</Link></Button>
      </div>
      <SafetyNotice />
    </div>
  );
}
