import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  api,
  refreshSession,
  setAccessToken,
  setSessionExpiredHandler,
  setTokenRefresher,
  type Schemas,
} from "@/api-client/client";

type Me = Schemas["MeOut"];
type Token = Schemas["TokenOut"];
type AuthConfig = Schemas["AuthConfigOut"];
/** "neon_auth": password sign-in through Neon Auth (ADR 0012). "local": RetailOS passwords (offline shop). */
export type AuthProviderName = "neon_auth" | "local";

async function loadNeonClient(url: string) {
  // Loaded only when the server uses Neon Auth, so the billing screen of an offline install stays small.
  const { createAuthClient } = await import("@neon/auth");
  return createAuthClient(url);
}
type NeonClient = Awaited<ReturnType<typeof loadNeonClient>>;

/** The session's 15-minute JWT. The SDK caches the session until shortly before the JWT expires, then refetches. */
async function neonToken(client: NeonClient): Promise<string | null> {
  const { data } = await client.getSession();
  return data?.session?.token ?? null;
}

function errorMessage(error: { message?: string; code?: string } | null | undefined, fallback: string): string {
  if (!error) return fallback;
  if (error.code === "INVALID_EMAIL_OR_PASSWORD") return "Wrong email or password";
  return error.message || fallback;
}

interface AuthState {
  me: Me | null;
  ready: boolean;
  provider: AuthProviderName;
  loginPassword: (login: string, password: string) => Promise<Me>;
  loginPin: (username: string, pin: string) => Promise<Me>;
  changePassword: (current: string, next: string) => Promise<void>;
  logout: () => Promise<void>;
  can: (permission: string) => boolean;
  reload: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [ready, setReady] = useState(false);
  const [provider, setProvider] = useState<AuthProviderName>("local");
  const neon = useRef<NeonClient | null>(null);
  const qc = useQueryClient();

  const loadMe = useCallback(async () => {
    const data = await api.get<Me>("/me");
    setMe(data);
    return data;
  }, []);

  /** Neon Auth session: every API call carries a 15-minute JWT, renewed from the sign-in service. */
  const adoptNeonTokens = useCallback(async (client: NeonClient) => {
    const token = await neonToken(client);
    setAccessToken(token);
    setTokenRefresher(() => neonToken(client));
    return Boolean(token);
  }, []);

  useEffect(() => {
    setSessionExpiredHandler(() => {
      setAccessToken(null);
      setMe(null);
    });
    (async () => {
      const config = await api.get<AuthConfig>("/auth/config").catch(() => null);
      if (config?.provider === "neon_auth" && config.neonAuthUrl) {
        setProvider("neon_auth");
        const client = await loadNeonClient(config.neonAuthUrl);
        neon.current = client;
        // A Neon Auth session from an earlier visit signs the user straight back in.
        const { data } = await client.getSession();
        if (data?.user && (await adoptNeonTokens(client))) {
          await loadMe();
          return;
        }
      }
      // A PIN-switch (or offline install) refresh cookie signs the user back in.
      setTokenRefresher(null);
      if (await refreshSession()) await loadMe();
    })()
      .catch(() => undefined)
      .finally(() => setReady(true));
  }, [loadMe, adoptNeonTokens]);

  const finishLocal = useCallback(
    async (t: Token) => {
      setTokenRefresher(null);
      setAccessToken(t.accessToken);
      qc.clear();
      return loadMe();
    },
    [loadMe, qc],
  );

  const loginNeon = useCallback(
    async (email: string, password: string) => {
      const client = neon.current;
      if (!client) throw new Error("The sign-in service isn't ready yet. Try again.");
      const { error } = await client.signIn.email({ email, password });
      if (error) throw new Error(errorMessage(error, "Sign-in failed"));
      if (!(await adoptNeonTokens(client))) throw new Error("Sign-in failed");
      qc.clear();
      // Tells RetailOS about the sign-in (audit log, last login) and returns the user with permissions.
      const data = await api.post<Me>("/auth/session");
      setMe(data);
      return data;
    },
    [qc, adoptNeonTokens],
  );

  const value = useMemo<AuthState>(
    () => ({
      me,
      ready,
      provider,
      loginPassword: async (login, password) =>
        provider === "neon_auth"
          ? loginNeon(login, password)
          : finishLocal(await api.post<Token>("/auth/login", { username: login, password })),
      // The quick PIN switch on the counter stays a RetailOS session in both modes (USR-04).
      loginPin: async (username, pin) => {
        const t = await api.post<Token>("/auth/pin-login", { username, pin });
        // End the previous person's Neon Auth session, or a reload would sign them back in on this counter.
        if (neon.current) await neon.current.signOut().catch(() => undefined);
        return finishLocal(t);
      },
      changePassword: async (current, next) => {
        if (provider === "neon_auth" && neon.current) {
          const { error } = await neon.current.changePassword({ currentPassword: current, newPassword: next });
          if (error) throw new Error(errorMessage(error, "Password was not changed"));
          await api.post("/auth/password-changed");
        } else {
          await api.post("/auth/change-password", { currentPassword: current, newPassword: next });
        }
        await loadMe();
      },
      logout: async () => {
        await api.post("/auth/logout").catch(() => undefined);
        if (neon.current) await neon.current.signOut().catch(() => undefined);
        setTokenRefresher(null);
        setAccessToken(null);
        setMe(null);
        qc.clear();
      },
      can: (permission) => Boolean(me?.permissions.includes(permission)),
      reload: async () => {
        await loadMe();
      },
    }),
    [me, ready, provider, loginNeon, finishLocal, qc, loadMe],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
