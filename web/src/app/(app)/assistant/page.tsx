"use client";

import clsx from "clsx";
import { SendHorizontal } from "lucide-react";
import { type FormEvent, Fragment, type ReactNode, useEffect, useRef, useState } from "react";
import { Button, PageHeader } from "@/components/ui";
import { ApiError, apiSend, useApi } from "@/lib/api";
import type { ChatReply, Evidence } from "@/lib/types";

type Message = { role: "user"; text: string } | { role: "assistant"; reply: ChatReply } | { role: "error"; text: string };

/** Renders the small subset of markdown the advisor produces (bold, bullet lists) without injecting HTML. */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? (
      <strong key={i} className="font-semibold text-ink">
        {part.slice(2, -2)}
      </strong>
    ) : (
      <Fragment key={i}>{part}</Fragment>
    ),
  );
}

function Answer({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let bullets: string[] = [];
  const flush = () => {
    if (bullets.length) {
      blocks.push(
        <ul key={`ul-${blocks.length}`} className="my-1.5 flex flex-col gap-1 pl-4">
          {bullets.map((b, i) => (
            <li key={i} className="list-disc">
              {inline(b)}
            </li>
          ))}
        </ul>,
      );
      bullets = [];
    }
  };
  for (const line of text.split("\n")) {
    if (/^\s*[-*]\s+/.test(line)) bullets.push(line.replace(/^\s*[-*]\s+/, ""));
    else {
      flush();
      if (line.trim()) blocks.push(<p key={`p-${blocks.length}`}>{inline(line)}</p>);
    }
  }
  flush();
  return <div className="flex flex-col gap-2 text-[15px] leading-relaxed text-ink-soft">{blocks}</div>;
}

function EvidenceBlock({ evidence }: { evidence: Evidence[] }) {
  if (!evidence.length) return null;
  return (
    <details className="mt-3 rounded-[var(--radius-control)] border border-grout-soft bg-porcelain/60 text-[13px]">
      <summary className="cursor-pointer px-3 py-2 font-medium text-ink-soft">Figures this answer is based on</summary>
      <div className="flex flex-col gap-3 px-3 pb-3">
        {evidence.map((e, i) => {
          const figures = (e.figures as Record<string, unknown> | undefined) ?? {};
          const rows = (e.rows as Array<Record<string, unknown>> | undefined) ?? [];
          const cols = rows[0] ? Object.keys(rows[0]) : [];
          return (
            <div key={i}>
              <p className="font-medium text-ink">
                {String(e.title ?? e.tool)}
                {e.period ? <span className="font-normal text-ink-faint">, {String(e.period)}</span> : null}
              </p>
              {Object.keys(figures).length > 0 && (
                <dl className="num mt-1 flex flex-wrap gap-x-5 gap-y-1">
                  {Object.entries(figures).map(([k, v]) => (
                    <div key={k}>
                      <dt className="inline text-ink-faint">{k.replace(/_/g, " ")}: </dt>
                      <dd className="inline">{typeof v === "number" ? v.toLocaleString("en-LK", { maximumFractionDigits: 2 }) : String(v)}</dd>
                    </div>
                  ))}
                </dl>
              )}
              {rows.length > 0 && (
                <div className="mt-2 overflow-x-auto">
                  <table className="num w-full text-left">
                    <thead>
                      <tr>
                        {cols.map((c) => (
                          <th key={c} className="border-b border-grout px-2 py-1 font-medium text-ink-faint">
                            {c.replace(/_/g, " ")}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {rows.slice(0, 12).map((r, ri) => (
                        <tr key={ri}>
                          {cols.map((c) => (
                            <td key={c} className="border-b border-grout-soft px-2 py-1">
                              {typeof r[c] === "number" ? (r[c] as number).toLocaleString("en-LK", { maximumFractionDigits: 2 }) : String(r[c] ?? "")}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </details>
  );
}

export default function AssistantPage() {
  const suggestions = useApi<string[]>("assistant/suggestions");
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [conversation, setConversation] = useState<string | undefined>();
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  async function ask(text: string) {
    const message = text.trim();
    if (message.length < 2 || busy) return;
    setDraft("");
    setBusy(true);
    setMessages((m) => [...m, { role: "user", text: message }]);
    try {
      const reply = await apiSend<ChatReply>("POST", "assistant/chat", { message, conversation_id: conversation });
      setConversation(reply.conversation_id);
      setMessages((m) => [...m, { role: "assistant", reply }]);
    } catch (err) {
      setMessages((m) => [...m, { role: "error", text: err instanceof ApiError ? err.message : "No answer came back. Try again." }]);
    } finally {
      setBusy(false);
    }
  }

  const lastSuggestions = [...messages].reverse().find((m): m is Extract<Message, { role: "assistant" }> => m.role === "assistant")?.reply.suggestions;
  const chips = (lastSuggestions?.length ? lastSuggestions : suggestions.data)?.slice(0, 5) ?? [];

  return (
    <>
      <PageHeader
        title="Ask ShelfSense"
        lede="Ask about sales, stock and reorders in plain words. Answers are built from your own figures, which are shown under each answer. Customer details are never sent to the language model."
      />
      <div className="flex max-w-[880px] flex-col gap-5">
        {messages.length === 0 && <p className="text-[15px] text-ink-soft">Try one of these, or type your own question.</p>}
        <div className="flex flex-col gap-5" aria-live="polite">
          {messages.map((m, i) =>
            m.role === "user" ? (
              <div key={i} className="self-end rounded-[var(--radius-panel)] rounded-br-[3px] bg-ink px-4 py-2.5 text-[15px] text-glaze">
                {m.text}
              </div>
            ) : m.role === "error" ? (
              <p key={i} role="alert" className="text-sm text-brick">
                {m.text}
              </p>
            ) : (
              <div key={i} className="rounded-[var(--radius-panel)] border border-grout bg-glaze px-5 py-4">
                <Answer text={m.reply.answer} />
                <EvidenceBlock evidence={m.reply.evidence} />
                <p className="mt-2 text-[12px] text-ink-faint">
                  {m.reply.generated_by === "llm" ? "Worded by the language model, figures checked against your data" : "Written directly from your data"}
                </p>
              </div>
            ),
          )}
          {busy && <p className="text-sm text-ink-faint">Looking at your figures…</p>}
          <div ref={end} />
        </div>
        <div className="flex flex-wrap gap-2">
          {chips.map((s) => (
            <button
              key={s}
              onClick={() => ask(s)}
              disabled={busy}
              className="rounded-full border border-grout bg-glaze px-3.5 py-1.5 text-[13.5px] text-ink-soft transition-colors hover:border-ink-faint hover:text-ink disabled:opacity-50"
            >
              {s}
            </button>
          ))}
        </div>
        <form
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            void ask(draft);
          }}
          className={clsx("flex items-end gap-2 rounded-[var(--radius-panel)] border border-grout bg-glaze p-2 focus-within:border-cobalt")}
        >
          <label htmlFor="question" className="sr-only">
            Your question
          </label>
          <textarea
            id="question"
            rows={2}
            maxLength={1000}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void ask(draft);
              }
            }}
            placeholder="Which tiles should I reorder before the Avurudu rush?"
            className="min-h-[44px] flex-1 resize-none bg-transparent px-2 py-1.5 text-[15px] focus:outline-none"
          />
          <Button type="submit" variant="primary" busy={busy} disabled={draft.trim().length < 2} aria-label="Ask">
            <SendHorizontal className="size-4" aria-hidden />
          </Button>
        </form>
      </div>
    </>
  );
}
