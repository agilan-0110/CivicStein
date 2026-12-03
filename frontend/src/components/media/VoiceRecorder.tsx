import { Mic, MicOff, Square, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";

const MAX_SECONDS = 90;

function supportedType(): string | undefined {
  if (typeof MediaRecorder === "undefined") return undefined;
  return ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"].find((t) => MediaRecorder.isTypeSupported(t));
}

/** Microphone recording with MediaRecorder, up to 90 seconds. */
export function VoiceRecorder({ audio, onChange }: { audio: Blob | null; onChange: (audio: Blob | null) => void }) {
  const recorder = useRef<MediaRecorder | null>(null);
  const [state, setState] = useState<"idle" | "recording" | "denied" | "unavailable">("idle");
  const [seconds, setSeconds] = useState(0);
  const [url, setUrl] = useState<string | null>(null);

  useEffect(() => {
    if (!audio) return setUrl(null);
    const next = URL.createObjectURL(audio);
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [audio]);

  useEffect(() => {
    if (state !== "recording") return;
    const timer = window.setInterval(() => setSeconds((s) => {
      if (s + 1 >= MAX_SECONDS) recorder.current?.stop();
      return s + 1;
    }), 1000);
    return () => window.clearInterval(timer);
  }, [state]);

  useEffect(() => () => recorder.current?.stream.getTracks().forEach((t) => t.stop()), []);

  async function start() {
    const mimeType = supportedType();
    if (!navigator.mediaDevices?.getUserMedia || !mimeType) return setState("unavailable");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const chunks: BlobPart[] = [];
      const media = new MediaRecorder(stream, { mimeType });
      media.ondataavailable = (event) => event.data.size && chunks.push(event.data);
      media.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        onChange(new Blob(chunks, { type: mimeType.split(";")[0] }));
        setState("idle");
      };
      recorder.current = media;
      setSeconds(0);
      media.start();
      setState("recording");
    } catch (error) {
      setState(error instanceof DOMException && error.name === "NotAllowedError" ? "denied" : "unavailable");
    }
  }

  return (
    <div className="space-y-3 rounded-lg border bg-card p-4">
      <div className="flex items-center justify-between gap-3">
        <div>
          <p className="font-semibold">Voice description</p>
          <p className="text-xs text-muted-foreground">Optional. English or தமிழ், up to {MAX_SECONDS} seconds.</p>
        </div>
        {state === "recording" ? (
          <Button variant="destructive" onClick={() => recorder.current?.stop()} aria-label="Stop recording"><Square />{seconds}s</Button>
        ) : (
          <Button variant="secondary" onClick={start} aria-label={audio ? "Record again" : "Start recording"}><Mic />{audio ? "Re-record" : "Record"}</Button>
        )}
      </div>
      {state === "recording" ? <p role="status" className="text-sm text-critical">Recording… speak clearly, then press stop.</p> : null}
      {state === "denied" ? <p role="alert" className="flex items-center gap-2 text-sm"><MicOff className="size-4" />Microphone permission was denied. You can type the description instead.</p> : null}
      {state === "unavailable" ? <p role="alert" className="flex items-center gap-2 text-sm"><MicOff className="size-4" />Voice recording is not available in this browser. Please type the description.</p> : null}
      {url ? (
        <div className="flex items-center gap-2">
          <audio controls src={url} className="h-10 w-full" aria-label="Recorded voice description" />
          <Button variant="ghost" size="icon" aria-label="Delete recording" onClick={() => onChange(null)}><Trash2 /></Button>
        </div>
      ) : null}
    </div>
  );
}
