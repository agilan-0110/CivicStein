import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { onSessionEnded } from "@/services/apiClient";
import { authService } from "@/services/authService";
import { tokenStore } from "@/services/tokenStore";
import type { Portal, User } from "@/types";

import type { AuthStatus } from "./routeGuard";

interface AuthState {
  status: AuthStatus;
  user: User | null;
  login: (email: string, password: string, portal: Portal) => Promise<User>;
  sandboxLogin: (role: string) => Promise<User>;
  logout: () => Promise<void>;
  setUser: (user: User) => void;
}

const AuthContext = createContext<AuthState | null>(null);

// Shared so React StrictMode's double effect still sends a single refresh.
let restoreOnce: Promise<User | null> | null = null;
function restoreSession(): Promise<User | null> {
  restoreOnce ??= authService.restore().catch(() => null);
  return restoreOnce;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [user, setUserState] = useState<User | null>(null);

  useEffect(() => {
    let active = true;
    restoreSession().then((restored) => {
      if (!active) return;
      setUserState(restored);
      setStatus(restored ? "authenticated" : "anonymous");
    });
    const unsubscribe = onSessionEnded(() => {
      tokenStore.clear();
      setUserState(null);
      setStatus("anonymous");
    });
    return () => {
      active = false;
      unsubscribe();
    };
  }, []);

  const finishLogin = useCallback((signedIn: User) => {
    restoreOnce = Promise.resolve(signedIn);
    setUserState(signedIn);
    setStatus("authenticated");
    return signedIn;
  }, []);

  const login = useCallback(async (email: string, password: string, portal: Portal) =>
    finishLogin(await authService.login(email, password, portal)), [finishLogin]);

  const sandboxLogin = useCallback(async (role: string) =>
    finishLogin(await authService.sandboxLogin(role)), [finishLogin]);

  const logout = useCallback(async () => {
    try {
      await authService.logout();
    } finally {
      restoreOnce = Promise.resolve(null);
      setUserState(null);
      setStatus("anonymous");
    }
  }, []);

  const setUser = useCallback((updated: User) =>
    setUserState((previous) => ({ ...updated, sandbox: previous?.sandbox })), []);

  const value = useMemo(
    () => ({ status, user, login, sandboxLogin, logout, setUser }),
    [status, user, login, sandboxLogin, logout, setUser],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}
