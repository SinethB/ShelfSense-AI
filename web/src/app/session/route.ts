import { type NextRequest, NextResponse } from "next/server";
import { errorJson, fetchMe } from "@/lib/server/backend";
import { COOKIE_BUSINESS, COOKIE_TOKEN } from "@/lib/server/config";

/** Who is signed in, which businesses they belong to, and which one is active. */
export async function GET(request: NextRequest) {
  const token = request.cookies.get(COOKIE_TOKEN)?.value;
  if (!token) return errorJson(401, "unauthenticated", "Sign in to continue.");
  const me = await fetchMe(token);
  if (!me) return errorJson(401, "unauthenticated", "Your session has expired. Sign in again.");
  const requested = request.cookies.get(COOKIE_BUSINESS)?.value;
  const active = me.memberships.find((m) => m.business_id === requested) ?? me.memberships[0] ?? null;
  return NextResponse.json(
    { user: { id: me.id, email: me.email, full_name: me.full_name }, memberships: me.memberships, active },
    {
      headers: { "cache-control": "no-store" },
    },
  );
}
