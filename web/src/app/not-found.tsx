import Link from "next/link";

export default function NotFound() {
  return (
    <main className="flex min-h-dvh flex-col items-start justify-center gap-3 px-8 sm:px-16">
      <h1 className="cond text-[48px] leading-none font-[760]">This page doesn&apos;t exist</h1>
      <p className="text-ink-soft">The link may be old, or the page has moved.</p>
      <Link href="/" className="font-medium text-cobalt hover:underline">
        Go to the overview
      </Link>
    </main>
  );
}
