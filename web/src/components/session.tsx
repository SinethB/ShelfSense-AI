"use client";

import { createContext, type ReactNode, useContext } from "react";
import useSWR from "swr";
import type { Role, Session } from "@/lib/types";

const RANK: Record<Role, number> = { viewer: 0, manager: 1, admin: 2, owner: 3 };

type SessionState = { session: Session | undefined; loading: boolean; refresh: () => Promise<unknown> };
const SessionContext = createContext<SessionState>({ session: undefined, loading: true, refresh: async () => undefined });

async function loadSession(): Promise<Session> {
  const res = await fetch("/session", { headers: { accept: "application/json" } });
  if (res.status === 401) {
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- full reload on purpose: clears every cached response from the previous session or business
    window.location.assign(`/login?next=${encodeURIComponent(window.location.pathname)}`);
    throw new Error("Signed out");
  }
  if (!res.ok) throw new Error("Could not load your session");
  return (await res.json()) as Session;
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const { data, isLoading, mutate } = useSWR("session", loadSession, { revalidateOnFocus: false });
  return <SessionContext value={{ session: data, loading: isLoading, refresh: mutate }}>{children}</SessionContext>;
}

export function useSession() {
  return useContext(SessionContext);
}

/** UI hint only: the API enforces roles on every request. */
export function useCan(minimum: Role): boolean {
  const { session } = useSession();
  const role = session?.active?.role;
  return role ? RANK[role] >= RANK[minimum] : false;
}

export function useCurrency(): string {
  return useSession().session?.active?.base_currency ?? "LKR";
}
