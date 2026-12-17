"use client";

import { useSearchParams } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";
import { Button, Field, Input } from "@/components/ui";
import { ApiError, sessionSend } from "@/lib/api";

/** Only same-site relative paths are allowed as a post-login destination. */
function safeNext(value: string | null): string {
  if (!value || !value.startsWith("/") || value.startsWith("//") || value.startsWith("/\\")) return "/";
  return value;
}

export function LoginForm() {
  const params = useSearchParams();
  const [mode, setMode] = useState<"local" | "supabase" | null>(null);
  const [email, setEmail] = useState("");

  useEffect(() => {
    fetch("/session/config")
      .then((r) => r.json() as Promise<{ mode: "local" | "supabase" }>)
      .then((c) => {
        setMode(c.mode);
        if (c.mode === "local") setEmail((e) => e || "demo@shelfsense.dev");
      })
      .catch(() => setMode("supabase"));
  }, []);
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await sessionSend<{ businesses: number }>("login", { email, password });
      window.location.assign(res.businesses === 0 ? "/settings?setup=1" : safeNext(params.get("next")));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Sign-in failed. Try again.");
      setBusy(false);
    }
  }

  return (
    <>
      <p className="mt-2 mb-8 min-h-[45px] text-[15px] text-ink-soft">
        {mode === "local" && "Development sign-in: enter any email. Use demo@shelfsense.dev to explore the sample shop."}
        {mode === "supabase" && "Use the email and password for your ShelfSense account."}
      </p>
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        <Field label="Email">
          {(id) => <Input id={id} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />}
        </Field>
        {mode === "supabase" && (
          <Field label="Password">
            {(id) => <Input id={id} type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />}
          </Field>
        )}
        {error && (
          <p role="alert" className="text-sm text-brick">
            {error}
          </p>
        )}
        <Button type="submit" variant="primary" busy={busy} disabled={mode === null} className="mt-2 w-full">
          Sign in
        </Button>
      </form>
    </>
  );
}
