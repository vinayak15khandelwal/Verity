import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { api, getToken, setToken, setUnauthorizedHandler } from "./api";
import type { TokenResponse, User } from "./types";

interface AuthState {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(() => getToken() !== "");

  const logout = useCallback(() => { setToken(""); setUser(null); }, []);
  const accept = useCallback((t: TokenResponse) => { setToken(t.access_token); setUser(t.user); }, []);

  useEffect(() => {
    setUnauthorizedHandler(logout);
    return () => setUnauthorizedHandler(null);
  }, [logout]);

  // Restore the session from a stored token (page reload).
  useEffect(() => {
    if (!getToken()) return;
    api.me().then(setUser).catch(() => setToken("")).finally(() => setLoading(false));
  }, []);

  const value = useMemo<AuthState>(() => ({
    user, loading, logout,
    login: async (email, password) => accept(await api.login(email, password)),
    register: async (email, password) => accept(await api.register(email, password)),
  }), [user, loading, logout, accept]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
