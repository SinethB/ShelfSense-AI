import { connection } from "next/server";
import { config } from "@/lib/server/config";

/** Public, non-secret: tells the sign-in form whether to ask for a password. */
export async function GET() {
  await connection();
  return Response.json({ mode: config.authMode }, { headers: { "cache-control": "no-store" } });
}
