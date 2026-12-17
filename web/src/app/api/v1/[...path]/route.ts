import type { NextRequest } from "next/server";
import { backendFetch, errorJson } from "@/lib/server/backend";
import { config, COOKIE_BUSINESS, COOKIE_TOKEN } from "@/lib/server/config";
import { isSameOrigin } from "@/lib/server/csrf";

/**
 * Backend-for-frontend proxy.
 *
 * The browser never sees the access token: it lives in an httpOnly cookie and is
 * attached here. The API still enforces membership and Row Level Security on every
 * call, so this layer adds defence in depth rather than replacing authorisation.
 */
const SEGMENT = /^[A-Za-z0-9._-]{1,120}$/;
const BLOCKED = new Set(["auth/dev-login"]);
const FORWARD_REQUEST_HEADERS = ["content-type", "x-request-id"];
const FORWARD_RESPONSE_HEADERS = ["content-type", "x-request-id", "retry-after", "content-disposition"];

async function handle(request: NextRequest, ctx: RouteContext<"/api/v1/[...path]">): Promise<Response> {
  const { path } = await ctx.params;
  if (!path.every((s) => SEGMENT.test(s) && s !== "." && s !== "..")) return errorJson(400, "bad_path", "Invalid API path.");
  const joined = path.join("/");
  if (BLOCKED.has(joined)) return errorJson(404, "not_found", "Not found.");

  const method = request.method.toUpperCase();
  if (method !== "GET" && !isSameOrigin(request)) return errorJson(403, "forbidden", "Cross-site request refused.");

  const token = request.cookies.get(COOKIE_TOKEN)?.value;
  if (!token) return errorJson(401, "unauthenticated", "Sign in to continue.");

  const headers = new Headers();
  for (const name of FORWARD_REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  const business = request.cookies.get(COOKIE_BUSINESS)?.value;
  if (business) headers.set("x-business-id", business);
  const forwardedFor = request.headers.get("x-forwarded-for");
  if (forwardedFor) headers.set("x-forwarded-for", forwardedFor);

  let body: ArrayBuffer | undefined;
  if (method !== "GET" && method !== "HEAD") {
    const declared = Number(request.headers.get("content-length") ?? 0);
    if (declared > config.maxBodyBytes) return errorJson(413, "too_large", "The request is too large.");
    body = await request.arrayBuffer();
    if (body.byteLength > config.maxBodyBytes) return errorJson(413, "too_large", "The request is too large.");
  }

  let upstream: Response;
  try {
    upstream = await backendFetch(`${joined}${request.nextUrl.search}`, token, { method, headers, body });
  } catch {
    return errorJson(502, "api_unreachable", "The ShelfSense API is not reachable right now.");
  }

  const out = new Headers({ "cache-control": "no-store" });
  for (const name of FORWARD_RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) out.set(name, value);
  }
  return new Response(upstream.status === 204 ? null : upstream.body, { status: upstream.status, headers: out });
}

export const GET = handle;
export const POST = handle;
export const PATCH = handle;
export const PUT = handle;
export const DELETE = handle;
