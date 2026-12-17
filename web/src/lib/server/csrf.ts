import "server-only";
import type { NextRequest } from "next/server";

/**
 * Cookie-authenticated mutations must come from our own origin.
 * SameSite=Lax already blocks most cross-site POSTs; this closes the rest
 * (same-site subdomains, older browsers).
 */
export function isSameOrigin(request: NextRequest): boolean {
  const site = request.headers.get("sec-fetch-site");
  if (site && site !== "same-origin") return false;
  const origin = request.headers.get("origin");
  if (!origin) return site === "same-origin";
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}
