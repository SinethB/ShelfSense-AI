import "server-only";
import { config } from "./config";

export type Membership = {
  business_id: string;
  business_name: string;
  role: "owner" | "admin" | "manager" | "viewer";
  base_currency: string;
};
export type Me = { id: string; email: string | null; full_name: string | null; memberships: Membership[] };

/** Call the API as the signed-in user. */
export function backendFetch(path: string, token: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("authorization", `Bearer ${token}`);
  headers.set("accept", "application/json");
  return fetch(`${config.backendUrl}/api/v1/${path}`, { ...init, headers, cache: "no-store", redirect: "manual" });
}

export async function fetchMe(token: string): Promise<Me | null> {
  const res = await backendFetch("auth/me", token);
  if (!res.ok) return null;
  return (await res.json()) as Me;
}

export function errorJson(status: number, code: string, message: string) {
  return Response.json({ error: { code, message } }, { status });
}
