import { type NextRequest, NextResponse } from "next/server";

/**
 * Optimistic check only: send visitors without a session cookie to the sign-in page.
 * Real authorisation happens in the API on every request.
 */
const TOKEN = process.env.NODE_ENV === "production" ? "__Host-ss_token" : "ss_token";

export function proxy(request: NextRequest) {
  if (request.cookies.has(TOKEN)) return NextResponse.next();
  const url = request.nextUrl.clone();
  const next = request.nextUrl.pathname + request.nextUrl.search;
  url.pathname = "/login";
  url.search = next && next !== "/" ? `?next=${encodeURIComponent(next)}` : "";
  return NextResponse.redirect(url);
}

export const config = {
  matcher: ["/((?!login|session|api|_next/static|_next/image|favicon.ico|icon.svg|robots.txt).*)"],
};
