"use client";

import clsx from "clsx";
import { Button, Empty, ErrorNote, Loading, PageHeader, Panel, toneFor } from "@/components/ui";
import { apiSend, useApi } from "@/lib/api";
import { relative } from "@/lib/format";
import type { Notification } from "@/lib/types";

const DOT: Record<string, string> = { critical: "bg-brick", high: "bg-brick", warning: "bg-ochre", medium: "bg-ochre", info: "bg-cobalt" };

export default function NotificationsPage() {
  const list = useApi<Notification[]>("notifications?limit=100");

  async function markRead(n: Notification) {
    await apiSend("POST", `notifications/${n.id}/read`);
    await list.mutate();
  }

  async function markAll() {
    const unread = list.data?.filter((n) => !n.read_at) ?? [];
    await Promise.all(unread.map((n) => apiSend("POST", `notifications/${n.id}/read`)));
    await list.mutate();
  }

  const unread = list.data?.filter((n) => !n.read_at).length ?? 0;
  return (
    <>
      <PageHeader
        title="Notifications"
        lede="Alerts from each forecast run: stock about to run out, unusual activity and new reorder suggestions."
        actions={
          unread > 0 && (
            <Button onClick={markAll} size="sm">
              Mark all as read
            </Button>
          )
        }
      />
      <Panel flush>
        {list.error && (
          <div className="p-5">
            <ErrorNote error={list.error} retry={() => list.mutate()} />
          </div>
        )}
        {!list.data && !list.error && <Loading />}
        {list.data && list.data.length === 0 && <Empty title="You're up to date">New alerts appear here after each forecast run.</Empty>}
        {list.data && list.data.length > 0 && (
          <ul>
            {list.data.map((n) => (
              <li key={n.id} className={clsx("flex gap-4 border-b border-grout-soft px-5 py-4", !n.read_at && "bg-cobalt-pale/25")}>
                <span
                  className={clsx("mt-2 size-2 shrink-0 rounded-full", n.read_at ? "bg-grout" : (DOT[n.severity] ?? DOT[toneFor(n.severity)] ?? "bg-cobalt"))}
                  aria-hidden
                />
                <div className="min-w-0 flex-1">
                  <p className={clsx("text-[15px]", !n.read_at && "font-semibold")}>{n.title}</p>
                  <p className="mt-0.5 max-w-[80ch] text-[14px] text-ink-soft">{n.body}</p>
                  <p className="mt-1 text-[12.5px] text-ink-faint">{relative(n.created_at)}</p>
                </div>
                {!n.read_at && (
                  <Button size="sm" variant="quiet" onClick={() => markRead(n)}>
                    Mark read
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </>
  );
}
