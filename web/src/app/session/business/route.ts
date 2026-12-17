import { type NextRequest, NextResponse } from "next/server";
import { errorJson, fetchMe } from "@/lib/server/backend";
import { COOKIE_BUSINESS, COOKIE_TOKEN, cookieOptions } from "@/lib/server/config";
import { isSameOrigin } from "@/lib/server/csrf";

/** Switch the active business. Membership is checked here and again by the API on every request. */
export async function POST(request: NextRequest) {
  if (!isSameOrigin(request)) return errorJson(403, "forbidden", "Cross-site request refused.");
  const token = request.cookies.get(COOKIE_TOKEN)?.value;
  if (!token) return errorJson(401, "unauthenticated", "Sign in to continue.");
  const body = (await request.json().catch(() => ({}))) as { business_id?: unknown };
  const id = typeof body.business_id === "string" ? body.business_id : "";
  const me = await fetchMe(token);
  if (!me) return errorJson(401, "unauthenticated", "Your session has expired. Sign in again.");
  if (!me.memberships.some((m) => m.business_id === id)) return errorJson(403, "forbidden", "You are not a member of that business.");
  const response = NextResponse.json({ ok: true });
  response.cookies.set(COOKIE_BUSINESS, id, cookieOptions(60 * 60 * 24 * 30));
  return response;
}
