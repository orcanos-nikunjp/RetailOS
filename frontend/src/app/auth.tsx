import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, refreshSession, setAccessToken, setSessionExpiredHandler, type Schemas } from "@/api-client/client";

type Me = Schemas["MeOut"];
type Token = Schemas["TokenOut"];

interface AuthState {
  me: Me | null;
  ready: boolean;
  loginPassword: (username: string, password: string) => Promise<Me>;
  loginPin: (username: string, pin: string) => Promise<Me>;
  logout: () => Promise<void>;
  can: (permission: string) => boolean;
  reload: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [ready, setReady] = useState(false);
  const qc = useQueryClient();

  const loadMe = useCallback(async () => {
    const data = await api.get<Me>("/me");
    setMe(data);
    return data;
  }, []);

  useEffect(() => {
    setSessionExpiredHandler(() => {
      setAccessToken(null);
      setMe(null);
    });
    // A refresh cookie from an earlier visit signs the user straight back in.
    refreshSession()
      .then((ok) => (ok ? loadMe() : undefined))
      .catch(() => undefined)
      .finally(() => setReady(true));
  }, [loadMe]);

  const finishLogin = useCallback(
    async (t: Token) => {
      setAccessToken(t.accessToken);
      qc.clear();
      return loadMe();
    },
    [loadMe, qc],
  );

  const value = useMemo<AuthState>(
    () => ({
      me,
      ready,
      loginPassword: async (username, password) => finishLogin(await api.post<Token>("/auth/login", { username, password })),
      loginPin: async (username, pin) => finishLogin(await api.post<Token>("/auth/pin-login", { username, pin })),
      logout: async () => {
        await api.post("/auth/logout").catch(() => undefined);
        setAccessToken(null);
        setMe(null);
        qc.clear();
      },
      can: (permission) => Boolean(me?.permissions.includes(permission)),
      reload: async () => {
        await loadMe();
      },
    }),
    [me, ready, finishLogin, qc, loadMe],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
