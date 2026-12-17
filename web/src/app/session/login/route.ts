import { type NextRequest, NextResponse } from "next/server";
import { errorJson, fetchMe } from "@/lib/server/backend";
import { config, COOKIE_BUSINESS, COOKIE_TOKEN, cookieOptions } from "@/lib/server/config";
import { isSameOrigin } from "@/lib/server/csrf";

const EMAIL = /^[^\s@]{1,64}@[^\s@]{1,190}\.[^\s@]{2,}$/;

// Small per-instance throttle so the sign-in form can't be used for password guessing at speed.
const attempts = new Map<string, number[]>();
function throttled(key: string, limit = 10, windowMs = 60_000): boolean {
  const now = Date.now();
  const recent = (attempts.get(key) ?? []).filter((t) => now - t < windowMs);
  recent.push(now);
  attempts.set(key, recent);
  if (attempts.size > 5000) attempts.clear();
  return recent.length > limit;
}

type Body = { email?: unknown; password?: unknown };

async function obtainToken(email: string, password: string): Promise<{ token: string; expiresIn: number } | { error: string; status: number }> {
  if (config.authMode === "supabase") {
    if (!config.supabaseUrl || !config.supabaseAnonKey) return { error: "Sign-in is not configured on this server.", status: 500 };
    if (!password) return { error: "Enter your password.", status: 400 };
    const res = await fetch(`${config.supabaseUrl}/auth/v1/token?grant_type=password`, {
      method: "POST",
      headers: { apikey: config.supabaseAnonKey, "content-type": "application/json" },
      body: JSON.stringify({ email, password }),
      cache: "no-store",
    });
    if (!res.ok) return { error: "That email and password don't match an account.", status: 401 };
    const data = (await res.json()) as { access_token: string; expires_in: number };
    return { token: data.access_token, expiresIn: data.expires_in };
  }
  const res = await fetch(`${config.backendUrl}/api/v1/auth/dev-login`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ email }),
    cache: "no-store",
  });
  if (!res.ok) return { error: "Sign-in failed. Check the email address and that the API is running.", status: res.status === 422 ? 400 : 502 };
  const data = (await res.json()) as { access_token: string; expires_in: number };
  return { token: data.access_token, expiresIn: data.expires_in };
}

export async function POST(request: NextRequest) {
  if (!isSameOrigin(request)) return errorJson(403, "forbidden", "Cross-site request refused.");
  const ip = request.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || "local";
  if (throttled(ip)) return errorJson(429, "rate_limited", "Too many sign-in attempts. Wait a minute and try again.");

  let body: Body;
  try {
    body = (await request.json()) as Body;
  } catch {
    return errorJson(400, "bad_request", "Send email and password as JSON.");
  }
  const email = typeof body.email === "string" ? body.email.trim().toLowerCase() : "";
  const password = typeof body.password === "string" ? body.password : "";
  if (!EMAIL.test(email)) return errorJson(400, "bad_request", "Enter a valid email address.");

  const result = await obtainToken(email, password);
  if ("error" in result) return errorJson(result.status, "sign_in_failed", result.error);

  const me = await fetchMe(result.token);
  if (!me) return errorJson(502, "sign_in_failed", "Signed in, but the API rejected the session.");

  const response = NextResponse.json({ ok: true, businesses: me.memberships.length });
  const maxAge = Math.max(60, Math.min(result.expiresIn, 60 * 60 * 12));
  response.cookies.set(COOKIE_TOKEN, result.token, cookieOptions(maxAge));
  const first = me.memberships[0]?.business_id;
  if (first) response.cookies.set(COOKIE_BUSINESS, first, cookieOptions(60 * 60 * 24 * 30));
  else response.cookies.delete(COOKIE_BUSINESS);
  return response;
}
