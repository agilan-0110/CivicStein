import { config } from "@/config";
import { tokenStore } from "@/services/tokenStore";
import type { AuthResponse } from "@/types";

/** Error carrying the backend {"error": {code, message, detail}} envelope. */
export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly detail: unknown = null,
    public readonly retryAfter: number | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

// Cookie-authenticated endpoints require this header (CSRF defence).
export const CSRF_HEADERS = { "X-CivicStein-CSRF": "1" } as const;

type Listener = () => void;
const sessionEndedListeners = new Set<Listener>();
export function onSessionEnded(listener: Listener): () => void {
  sessionEndedListeners.add(listener);
  return () => sessionEndedListeners.delete(listener);
}

async function parseError(response: Response): Promise<ApiError> {
  const retry = response.headers.get("Retry-After");
  let body: { error?: { code?: string; message?: string; detail?: unknown } } = {};
  try {
    body = await response.json();
  } catch {
    // Non-JSON error bodies fall back to a generic message.
  }
  return new ApiError(
    response.status,
    body.error?.code ?? "HTTP_ERROR",
    body.error?.message ?? "The request failed. Try again.",
    body.error?.detail ?? null,
    retry ? Number.parseInt(retry, 10) || null : null,
  );
}

async function send(path: string, init: RequestInit = {}, withToken = true): Promise<Response> {
  const headers = new Headers(init.headers);
  // FormData must keep the browser-generated multipart boundary header.
  if (init.body !== undefined && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const token = tokenStore.get();
  // An explicit Authorization header (for example a guest credential) is never overwritten.
  if (withToken && token && !headers.has("Authorization")) headers.set("Authorization", `Bearer ${token}`);
  return fetch(`${config.apiBaseUrl}${path}`, {
    ...init,
    headers,
    credentials: "include",
    cache: "no-store",
  });
}

// One refresh at a time. Parallel refreshes would present the same cookie
// twice, which the backend treats as token reuse and revokes the session.
let refreshInFlight: Promise<AuthResponse> | null = null;

function sessionId(token: string | null): string | undefined {
  try {
    const payload = token?.split(".")[1];
    if (!payload) return undefined;
    const claims = JSON.parse(atob(payload.replace(/-/g, "+").replace(/_/g, "/")));
    return typeof claims.sid === "string" ? claims.sid : undefined;
  } catch {
    return undefined;
  }
}

export async function waitForSessionRefresh(): Promise<void> {
  await refreshInFlight?.catch(() => undefined);
}

export function refreshSession(): Promise<AuthResponse> {
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      const sid = sessionId(tokenStore.get());
      const headers = new Headers(CSRF_HEADERS);
      if (sid) headers.set("X-CivicStein-Session", sid);
      const response = await send("/auth/refresh", { method: "POST", headers }, false);
      if (!response.ok) {
        tokenStore.clear();
        throw await parseError(response);
      }
      const body = (await response.json()) as AuthResponse;
      tokenStore.set(body.access_token);
      return body;
    })().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

/** JSON request. On a 401 it refreshes once and retries once. */
export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const originalSession = sessionId(tokenStore.get());
  let response = await send(path, init);
  if (response.status === 401 && tokenStore.get() && !path.startsWith("/auth/")) {
    if (originalSession !== sessionId(tokenStore.get())) throw await parseError(response);
    try {
      await refreshSession();
    } catch {
      sessionEndedListeners.forEach((listener) => listener());
      throw await parseError(response);
    }
    if (originalSession !== sessionId(tokenStore.get())) throw await parseError(response);
    response = await send(path, init);
  }
  if (!response.ok) throw await parseError(response);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const json = (body: unknown): RequestInit => ({ body: JSON.stringify(body) });

/** Multipart upload with progress (XHR). Sends the bearer token only when asked. */
export function uploadForm<T>(path: string, form: FormData, options: { withToken: boolean; onProgress?: (fraction: number) => void }): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${config.apiBaseUrl}${path}`);
    xhr.withCredentials = true;
    const token = tokenStore.get();
    if (options.withToken && token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) options.onProgress?.(event.loaded / event.total);
    };
    xhr.onerror = () => reject(new ApiError(0, "NETWORK_ERROR", "The upload could not reach the server. Check your connection and retry."));
    xhr.ontimeout = xhr.onerror;
    xhr.onload = () => {
      let body: { error?: { code?: string; message?: string; detail?: unknown } } & Record<string, unknown> = {};
      try {
        body = JSON.parse(xhr.responseText || "{}");
      } catch {
        // fall through to a generic error
      }
      if (xhr.status >= 200 && xhr.status < 300) return resolve(body as T);
      const retry = xhr.getResponseHeader("Retry-After");
      reject(new ApiError(xhr.status, body.error?.code ?? "HTTP_ERROR", body.error?.message ?? "The upload failed. Try again.",
        body.error?.detail ?? null, retry ? Number.parseInt(retry, 10) || null : null));
    };
    xhr.send(form);
  });
}
