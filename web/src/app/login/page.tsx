import type { Metadata } from "next";
import { Suspense } from "react";
import { BrandMark } from "@/components/brand";
import { LoginForm } from "./login-form";

export const metadata: Metadata = { title: "Sign in" };

// A fixed, decorative wall: what the overview's shelf wall looks like for a healthy shop with a few gaps.
const ODD: Record<number, string> = { 4: "o", 10: "b", 17: "o", 26: "p", 32: "b", 41: "o", 53: "p", 58: "o", 67: "b", 75: "o", 83: "p", 90: "o" };
const PATTERN = Array.from({ length: 96 }, (_, i) => ODD[i] ?? "m").join("");
const COLOR: Record<string, string> = { m: "#2e7d5b", o: "#b97c0e", b: "#c0392b", p: "#dbe4fa" };

export default function LoginPage() {
  return (
    <main className="grid min-h-dvh lg:grid-cols-[1.1fr_1fr]">
      <section className="relative hidden flex-col justify-between overflow-hidden bg-ink p-12 lg:flex" aria-hidden>
        <div className="flex items-center gap-2.5">
          <BrandMark className="size-8" />
          <span className="cond text-[28px] font-[760] text-porcelain">ShelfSense</span>
        </div>
        <div className="grid w-full max-w-[520px] grid-cols-12 gap-[5px] rounded-md bg-[#2a3842] p-[5px]">
          {PATTERN.split("").map((c, i) => (
            <span key={i} className="aspect-square rounded-[3px]" style={{ background: COLOR[c], opacity: c === "m" ? 0.9 : 1 }} />
          ))}
        </div>
        <p className="cond max-w-[18ch] text-[44px] leading-[1.02] font-[720] text-porcelain">Know which shelves will run empty before your customers do.</p>
      </section>
      <section className="flex items-center justify-center px-6 py-12">
        <div className="w-full max-w-[380px]">
          <div className="mb-8 flex items-center gap-2 lg:hidden">
            <BrandMark className="size-7" />
            <span className="cond text-[24px] font-[760]">ShelfSense</span>
          </div>
          <h1 className="cond text-[40px] leading-none font-[750]">Sign in</h1>
          <Suspense>
            <LoginForm />
          </Suspense>
        </div>
      </section>
    </main>
  );
}
