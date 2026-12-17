/**
 * Public build-time configuration. EXPO_PUBLIC_* values are bundled into the app, so only
 * non-secret values belong here: never a service-role key or an API secret.
 */
const apiUrl = (process.env.EXPO_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");

if (!__DEV__ && !apiUrl.startsWith("https://")) {
  throw new Error("EXPO_PUBLIC_API_URL must use https in release builds");
}

export const config = {
  apiUrl,
  /** "local" uses the API's development sign-in (the API refuses it in production). */
  authMode: (process.env.EXPO_PUBLIC_AUTH_MODE ?? "local") as "local" | "supabase",
  supabaseUrl: process.env.EXPO_PUBLIC_SUPABASE_URL?.replace(/\/+$/, ""),
  /** The Supabase anon key is designed to be public; Row Level Security protects the data. */
  supabaseAnonKey: process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY,
};
