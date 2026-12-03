// The access token lives only in this module's memory. It is never written to
// localStorage, sessionStorage, IndexedDB or Cache Storage. A page reload
// recovers a session through the HttpOnly refresh cookie instead.
let accessToken: string | null = null;

export const tokenStore = {
  get: (): string | null => accessToken,
  set: (token: string | null): void => {
    accessToken = token;
  },
  clear: (): void => {
    accessToken = null;
  },
};