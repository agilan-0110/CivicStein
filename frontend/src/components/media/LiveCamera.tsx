import { Camera, CameraOff, RotateCcw } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";

type CameraState = "idle" | "starting" | "live" | "denied" | "unavailable";

/** Live camera capture only (no gallery picker). Output: JPEG blob and capture time. */
export function LiveCamera({ photo, onCapture, onClear }: {
  photo: Blob | null;
  onCapture: (photo: Blob, capturedAt: string) => void;
  onClear: () => void;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const [state, setState] = useState<CameraState>("idle");
  const [preview, setPreview] = useState<string | null>(null);

  const stop = useCallback(() => {
    stream.current?.getTracks().forEach((track) => track.stop());
    stream.current = null;
  }, []);

  useEffect(() => {
    if (!photo) {
      setPreview(null);
      return;
    }
    const url = URL.createObjectURL(photo);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [photo]);

  useEffect(() => stop, [stop]);

  async function start() {
    if (!navigator.mediaDevices?.getUserMedia) return setState("unavailable");
    setState("starting");
    try {
      stream.current = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" }, width: { ideal: 1600 } }, audio: false });
      setState("live");
      requestAnimationFrame(() => {
        if (video.current && stream.current) {
          video.current.srcObject = stream.current;
          void video.current.play();
        }
      });
    } catch (error) {
      setState(error instanceof DOMException && error.name === "NotAllowedError" ? "denied" : "unavailable");
    }
  }

  function capture() {
    const element = video.current;
    if (!element || !element.videoWidth) return;
    const canvas = document.createElement("canvas");
    const scale = Math.min(1, 1600 / element.videoWidth);
    canvas.width = Math.round(element.videoWidth * scale);
    canvas.height = Math.round(element.videoHeight * scale);
    canvas.getContext("2d")?.drawImage(element, 0, 0, canvas.width, canvas.height);
    canvas.toBlob((blob) => {
      if (blob) {
        onCapture(blob, new Date().toISOString());
        stop();
        setState("idle");
      }
    }, "image/jpeg", 0.85);
  }

  if (preview) {
    return (
      <div className="space-y-3">
        <img src={preview} alt="Captured evidence" className="w-full rounded-lg border object-cover" />
        <Button variant="outline" onClick={() => { onClear(); void start(); }}><RotateCcw />Retake photo</Button>
      </div>
    );
  }
  if (state === "live" || state === "starting") {
    return (
      <div className="space-y-3">
        <video ref={video} playsInline muted className="aspect-[4/3] w-full rounded-lg bg-graphite object-cover" aria-label="Live camera preview" />
        <Button size="lg" className="w-full" onClick={capture} disabled={state !== "live"}><Camera />Capture photo</Button>
      </div>
    );
  }
  return (
    <div className="space-y-3 rounded-lg border border-dashed p-5 text-center">
      {state === "denied" ? (
        <p role="alert" className="text-sm"><CameraOff className="mx-auto mb-2 size-6" aria-hidden="true" />Camera permission was denied. Allow camera access in your browser settings, or continue with a safety exception below.</p>
      ) : state === "unavailable" ? (
        <p role="alert" className="text-sm"><CameraOff className="mx-auto mb-2 size-6" aria-hidden="true" />No camera is available on this device. You can continue with a safety exception below.</p>
      ) : (
        <p className="text-sm text-muted-foreground">Take a live photo from a safe distance. Gallery uploads are not used, so the capture time is recorded.</p>
      )}
      <Button size="lg" className="w-full" onClick={start}><Camera />{state === "idle" ? "Open camera" : "Try again"}</Button>
    </div>
  );
}
