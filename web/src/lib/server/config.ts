import "server-only";

/** Server-only configuration. Nothing here is ever sent to the browser. */
const isProd = process.env.NODE_ENV === "production";

function backendUrl(): string {
  const url = (process.env.BACKEND_URL ?? "http://localhost:8000").replace(/\/+$/, "");
  const internal = /^http:\/\/(localhost|127\.0\.0\.1|api)(:\d+)?$/.test(url);
  if (isProd && !url.startsWith("https://") && !internal) {
    throw new Error("BACKEND_URL must use https in production (or an internal service address)");
  }
  return url;
}

export const config = {
  isProd,
  backendUrl: backendUrl(),
  /** "local" uses the API's development login; "supabase" signs in with Supabase Auth. */
  authMode: (process.env.AUTH_MODE ?? "local") as "local" | "supabase",
  supabaseUrl: process.env.SUPABASE_URL?.replace(/\/+$/, ""),
  supabaseAnonKey: process.env.SUPABASE_ANON_KEY,
  /** Largest request body forwarded to the API (the API itself caps uploads at 15 MB). */
  maxBodyBytes: 16 * 1024 * 1024,
};

/** `__Host-` cookies must be Secure, path=/ and host-only, which hardens them against subdomain injection. */
export const COOKIE_TOKEN = isProd ? "__Host-ss_token" : "ss_token";
export const COOKIE_BUSINESS = isProd ? "__Host-ss_business" : "ss_business";

export function cookieOptions(maxAge: number) {
  return { httpOnly: true, secure: isProd, sameSite: "lax" as const, path: "/", maxAge };
}
