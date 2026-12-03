import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

import type { SubmitResult } from "@/types";

export type ReportLanguage = "en" | "ta" | "auto";

export interface DeviceFix {
  latitude: number;
  longitude: number;
  accuracy: number;
  capturedAt: string;
}

export interface ReportDraft {
  description: string;
  language: ReportLanguage;
  audio: Blob | null;
  photo: Blob | null;
  photoCapturedAt: string | null;
  device: DeviceFix | null;
  manual: { latitude: number; longitude: number } | null;
  landmark: string;
  safetyReason: string;
  aiConsent: boolean;
}

const EMPTY: ReportDraft = {
  description: "", language: "auto", audio: null, photo: null, photoCapturedAt: null, device: null, manual: null,
  landmark: "", safetyReason: "", aiConsent: false,
};

interface DraftState {
  draft: ReportDraft;
  update: (patch: Partial<ReportDraft>) => void;
  result: SubmitResult | null;
  setResult: (result: SubmitResult) => void;
  reset: () => void;
}

const DraftContext = createContext<DraftState | null>(null);

/** Held in memory only: media, location and the guest credential never touch browser storage. */
export function ReportDraftProvider({ children }: { children: ReactNode }) {
  const [draft, setDraft] = useState<ReportDraft>(EMPTY);
  const [result, setResultState] = useState<SubmitResult | null>(null);
  const update = useCallback((patch: Partial<ReportDraft>) => setDraft((d) => ({ ...d, ...patch })), []);
  const setResult = useCallback((r: SubmitResult) => setResultState(r), []);
  const reset = useCallback(() => {
    setDraft(EMPTY);
    setResultState(null);
  }, []);
  const value = useMemo(() => ({ draft, update, result, setResult, reset }), [draft, update, result, setResult, reset]);
  return <DraftContext.Provider value={value}>{children}</DraftContext.Provider>;
}

export function useReportDraft(): DraftState {
  const context = useContext(DraftContext);
  if (!context) throw new Error("useReportDraft must be used inside ReportDraftProvider");
  return context;
}

/** Builds the multipart body expected by POST /api/v1/complaints. */
export function buildReportForm(draft: ReportDraft): FormData {
  const form = new FormData();
  form.set("description", draft.description.trim());
  form.set("language", draft.language);
  const position = draft.manual ?? draft.device;
  if (position) {
    form.set("latitude", String(position.latitude));
    form.set("longitude", String(position.longitude));
    form.set("location_source", draft.manual ? "manual" : "device");
  } else {
    form.set("location_source", "none");
  }
  if (draft.device) {
    form.set("accuracy", String(draft.device.accuracy));
    if (draft.manual) {
      form.set("device_latitude", String(draft.device.latitude));
      form.set("device_longitude", String(draft.device.longitude));
    }
  }
  const captured = draft.photoCapturedAt ?? draft.device?.capturedAt;
  if (captured) form.set("captured_at", captured);
  if (draft.landmark.trim()) form.set("landmark", draft.landmark.trim());
  if (draft.safetyReason.trim()) form.set("safety_reason", draft.safetyReason.trim());
  form.set("ai_consent", draft.aiConsent ? "true" : "false");
  if (draft.photo) form.set("photo", draft.photo, "capture.jpg");
  if (draft.audio) form.set("audio", draft.audio, `voice.${draft.audio.type.includes("mp4") ? "m4a" : draft.audio.type.includes("ogg") ? "ogg" : "webm"}`);
  return form;
}

export const needsSafetyReason = (draft: ReportDraft) => !draft.photo || !(draft.manual ?? draft.device);
