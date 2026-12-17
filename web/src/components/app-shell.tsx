"use client";

import clsx from "clsx";
import {
  Bell,
  Boxes,
  ChartSpline,
  ClipboardCheck,
  FileUp,
  Gauge,
  LayoutGrid,
  LogOut,
  Menu,
  MessageSquareText,
  Package,
  Settings,
  TriangleAlert,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { type ReactNode, useState } from "react";
import { sessionSend, useApi } from "@/lib/api";
import type { Notification } from "@/lib/types";
import { BrandMark } from "./brand";
import { SessionProvider, useSession } from "./session";
import { ToastProvider } from "./ui";

const NAV = [
  { href: "/", label: "Overview", icon: LayoutGrid },
  { href: "/inventory", label: "Stock", icon: Boxes },
  { href: "/products", label: "Products", icon: Package },
  { href: "/forecasts", label: "Demand forecast", icon: ChartSpline },
  { href: "/insights", label: "Risks and alerts", icon: TriangleAlert },
  { href: "/reorders", label: "Reorders", icon: ClipboardCheck },
  { href: "/imports", label: "Data imports", icon: FileUp },
  { href: "/assistant", label: "Ask ShelfSense", icon: MessageSquareText },
  { href: "/models", label: "Model health", icon: Gauge },
  { href: "/settings", label: "Settings", icon: Settings },
];

function isActive(pathname: string, href: string) {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

function BusinessSwitcher() {
  const { session, refresh } = useSession();
  const router = useRouter();
  if (!session) return <div className="h-10" />;
  const memberships = session.memberships;
  if (memberships.length <= 1) {
    return (
      <div className="px-3">
        <p className="line-clamp-2 text-[13.5px] leading-snug font-medium text-porcelain">{session.active?.business_name ?? "No business yet"}</p>
        {session.active && <p className="text-[12px] text-porcelain/55 capitalize">{session.active.role}</p>}
      </div>
    );
  }
  return (
    <div className="px-3">
      <label htmlFor="business" className="sr-only">
        Business
      </label>
      <select
        id="business"
        value={session.active?.business_id}
        onChange={async (e) => {
          await sessionSend("business", { business_id: e.target.value });
          await refresh();
          router.refresh();
          window.location.reload();
        }}
        className="h-9 w-full rounded-[var(--radius-control)] border border-porcelain/20 bg-transparent px-2 text-[13.5px] text-porcelain"
      >
        {memberships.map((m) => (
          <option key={m.business_id} value={m.business_id} className="text-ink">
            {m.business_name}
          </option>
        ))}
      </select>
    </div>
  );
}

function NotificationsLink({ onNavigate }: { onNavigate: () => void }) {
  const { data } = useApi<Notification[]>("notifications?unread_only=true", { refreshInterval: 60_000 });
  const unread = data?.length ?? 0;
  return (
    <Link
      href="/notifications"
      onClick={onNavigate}
      className="flex h-9 items-center gap-3 rounded-[var(--radius-control)] px-3 text-[14px] text-porcelain/75 hover:bg-porcelain/8 hover:text-porcelain"
    >
      <Bell className="size-[18px]" aria-hidden />
      Notifications
      {unread > 0 && (
        <span className="num ml-auto rounded-full bg-ochre px-1.5 text-[11.5px] font-semibold text-ink" aria-label={`${unread} unread`}>
          {unread}
        </span>
      )}
    </Link>
  );
}

function Sidebar({ onNavigate }: { onNavigate: () => void }) {
  const pathname = usePathname();
  const { session } = useSession();
  const [signingOut, setSigningOut] = useState(false);
  return (
    <div className="flex h-full flex-col gap-6 bg-ink py-5">
      <Link href="/" onClick={onNavigate} className="flex items-center gap-2.5 px-6">
        <BrandMark className="size-7" />
        <span className="cond text-[24px] font-[760] tracking-[-0.01em] text-porcelain">ShelfSense</span>
      </Link>
      <BusinessSwitcher />
      <nav aria-label="Main" className="flex flex-1 flex-col gap-0.5 overflow-y-auto px-3">
        {NAV.map(({ href, label, icon: Icon }) => {
          const active = isActive(pathname, href);
          return (
            <Link
              key={href}
              href={href}
              onClick={onNavigate}
              aria-current={active ? "page" : undefined}
              className={clsx(
                "flex h-9 items-center gap-3 rounded-[var(--radius-control)] px-3 text-[14px] transition-colors",
                active ? "bg-porcelain text-ink" : "text-porcelain/75 hover:bg-porcelain/8 hover:text-porcelain",
              )}
            >
              <Icon className="size-[18px]" aria-hidden />
              {label}
            </Link>
          );
        })}
      </nav>
      <div className="flex flex-col gap-0.5 border-t border-porcelain/10 px-3 pt-4">
        <NotificationsLink onNavigate={onNavigate} />
        <button
          disabled={signingOut}
          onClick={async () => {
            setSigningOut(true);
            await sessionSend("logout").catch(() => undefined);
            // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- full reload on purpose: clears every cached response from the previous session or business
            window.location.assign("/login");
          }}
          className="flex h-9 items-center gap-3 rounded-[var(--radius-control)] px-3 text-left text-[14px] text-porcelain/75 hover:bg-porcelain/8 hover:text-porcelain"
        >
          <LogOut className="size-[18px]" aria-hidden />
          <span className="truncate">Sign out{session?.user.email ? ` ${session.user.email}` : ""}</span>
        </button>
      </div>
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <SessionProvider>
      <ToastProvider>
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-glaze focus:px-3 focus:py-2"
        >
          Skip to content
        </a>
        <div className="min-h-dvh lg:grid lg:grid-cols-[248px_1fr]">
          <aside className="sticky top-0 hidden h-dvh lg:block">
            <Sidebar onNavigate={() => undefined} />
          </aside>
          <div className="flex items-center justify-between bg-ink px-4 py-3 lg:hidden">
            <Link href="/" className="flex items-center gap-2">
              <BrandMark className="size-6" />
              <span className="cond text-[21px] font-[760] text-porcelain">ShelfSense</span>
            </Link>
            <button onClick={() => setOpen(true)} aria-label="Open menu" aria-expanded={open} className="rounded p-2 text-porcelain">
              <Menu className="size-5" aria-hidden />
            </button>
          </div>
          {open && (
            <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Menu">
              <button className="absolute inset-0 bg-ink/40" aria-label="Close menu" onClick={() => setOpen(false)} />
              <div className="absolute inset-y-0 left-0 w-[264px]">
                <Sidebar onNavigate={() => setOpen(false)} />
              </div>
            </div>
          )}
          <main id="main" className="min-w-0 px-4 py-7 sm:px-8 lg:px-10 lg:py-9">
            <div className="mx-auto max-w-[1320px]">{children}</div>
          </main>
        </div>
      </ToastProvider>
    </SessionProvider>
  );
}
