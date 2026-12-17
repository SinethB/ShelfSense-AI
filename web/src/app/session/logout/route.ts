import { type NextRequest, NextResponse } from "next/server";
import { errorJson } from "@/lib/server/backend";
import { COOKIE_BUSINESS, COOKIE_TOKEN } from "@/lib/server/config";
import { isSameOrigin } from "@/lib/server/csrf";

export async function POST(request: NextRequest) {
  if (!isSameOrigin(request)) return errorJson(403, "forbidden", "Cross-site request refused.");
  const response = NextResponse.json({ ok: true });
  response.cookies.delete(COOKIE_TOKEN);
  response.cookies.delete(COOKIE_BUSINESS);
  return response;
}
