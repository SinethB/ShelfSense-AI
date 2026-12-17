import * as SecureStore from "expo-secure-store";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { config } from "./config";
import type { Me, Membership } from "./types";

// Tokens live in the platform keychain / keystore, never in AsyncStorage.
const TOKEN_KEY = "shelfsense.token";
const BUSINESS_KEY = "shelfsense.business";

type AuthState = {
  ready: boolean;
  token: string | null;
  me: Me | null;
  business: Membership | null;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  selectBusiness: (id: string) => Promise<void>;
};

const AuthContext = createContext<AuthState | null>(null);

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function errorFrom(res: Response, fallback: string): Promise<ApiError> {
  const body = (await res.json().catch(() => null)) as { error?: { message?: string } } | null;
  return new ApiError(res.status, body?.error?.message ?? fallback);
}

async function obtainToken(email: string, password: string): Promise<string> {
  if (config.authMode === "supabase") {
    if (!config.supabaseUrl || !config.supabaseAnonKey) throw new ApiError(0, "Sign-in is not configured in this build.");
    const res = await fetch(`${config.supabaseUrl}/auth/v1/token?grant_type=password`, {
      method: "POST",
      headers: { apikey: config.supabaseAnonKey, "content-type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    if (!res.ok) throw new ApiError(res.status, "That email and password don't match an account.");
    return ((await res.json()) as { access_token: string }).access_token;
  }
  const res = await fetch(`${config.apiUrl}/api/v1/auth/dev-login`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ email }),
  });
  if (!res.ok) throw await errorFrom(res, "Sign-in failed. Check the email address.");
  return ((await res.json()) as { access_token: string }).access_token;
}

async function fetchMe(token: string): Promise<Me | null> {
  const res = await fetch(`${config.apiUrl}/api/v1/auth/me`, { headers: { authorization: `Bearer ${token}` } });
  return res.ok ? ((await res.json()) as Me) : null;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [token, setToken] = useState<string | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [businessId, setBusinessId] = useState<string | null>(null);

  const signOut = useCallback(async () => {
    await SecureStore.deleteItemAsync(TOKEN_KEY);
    setToken(null);
    setMe(null);
  }, []);

  useEffect(() => {
    (async () => {
      const stored = await SecureStore.getItemAsync(TOKEN_KEY);
      const storedBusiness = await SecureStore.getItemAsync(BUSINESS_KEY);
      if (stored) {
        const profile = await fetchMe(stored).catch(() => null);
        if (profile) {
          setToken(stored);
          setMe(profile);
          setBusinessId(storedBusiness);
        } else await SecureStore.deleteItemAsync(TOKEN_KEY);
      }
      setReady(true);
    })();
  }, []);

  const signIn = useCallback(async (email: string, password: string) => {
    const t = await obtainToken(email.trim().toLowerCase(), password);
    const profile = await fetchMe(t);
    if (!profile) throw new ApiError(401, "Signed in, but the API rejected the session.");
    await SecureStore.setItemAsync(TOKEN_KEY, t);
    setToken(t);
    setMe(profile);
  }, []);

  const selectBusiness = useCallback(async (id: string) => {
    await SecureStore.setItemAsync(BUSINESS_KEY, id);
    setBusinessId(id);
  }, []);

  const business = me?.memberships.find((m) => m.business_id === businessId) ?? me?.memberships[0] ?? null;
  const value = useMemo(() => ({ ready, token, me, business, signIn, signOut, selectBusiness }), [ready, token, me, business, signIn, signOut, selectBusiness]);
  return <AuthContext value={value}>{children}</AuthContext>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

/** Authenticated API client bound to the active business. The API re-checks membership on every call. */
export function useApi() {
  const { token, business, signOut } = useAuth();
  return useCallback(
    async <T,>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> => {
      if (!token) throw new ApiError(401, "Sign in to continue.");
      const headers: Record<string, string> = { authorization: `Bearer ${token}`, accept: "application/json" };
      if (business) headers["x-business-id"] = business.business_id;
      if (init.body !== undefined) headers["content-type"] = "application/json";
      const res = await fetch(`${config.apiUrl}/api/v1/${path}`, {
        method: init.method ?? "GET",
        headers,
        body: init.body === undefined ? undefined : JSON.stringify(init.body),
      });
      if (res.status === 401) {
        await signOut();
        throw new ApiError(401, "Your session has expired. Sign in again.");
      }
      if (!res.ok) throw await errorFrom(res, `Request failed (${res.status})`);
      return (res.status === 204 ? undefined : await res.json()) as T;
    },
    [token, business, signOut],
  );
}
