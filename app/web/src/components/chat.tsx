"use client";

import Link from "next/link";
import { FormEvent, useEffect, useRef, useState } from "react";
import { ApiFailure, call, errorMessage } from "@/lib/client/api";
import { announceDataChanged } from "@/lib/client/changes";

/** The answer of POST /v1/chat and /v1/chat/confirm (agent-service). */
interface ChatReply {
  conversation_id: string;
  reply: string;
  trace_id: string;
  pending_action: { tool: string; summary: string } | null;
  sources: Source[];
}

/** A help article the answer is based on; it links to the article's Help centre page. */
interface Source {
  article_id: string;
  title: string;
}

interface Line {
  id: number;
  who: "customer" | "assistant" | "note";
  text: string;
  sources?: Source[];
}

const GREETING =
  "Hi, I'm CardVault's support assistant. Ask me about your cards, your wallet or your " +
  "wallet purchases.";

/**
 * The support assistant, bottom-right on every signed-in page. One conversation per open
 * page: it starts with the first message and lives until the page reloads or "New chat".
 * When the assistant proposes an action, Confirm and Cancel replace the message box until
 * the customer answers; nothing changes at the bank before Confirm.
 */
export function Chat() {
  const [open, setOpen] = useState(false);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [lines, setLines] = useState<Line[]>([{ id: 0, who: "assistant", text: GREETING }]);
  const [pending, setPending] = useState<ChatReply["pending_action"]>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const nextId = useRef(1);
  const listRef = useRef<HTMLOListElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  // Keep the newest message in view: the list itself is the part that scrolls.
  useEffect(() => {
    const list = listRef.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [lines, pending, busy, open]);
  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  function add(who: Line["who"], text: string, sources?: Source[]) {
    setLines((l) => [...l, { id: nextId.current++, who, text, sources }]);
  }

  function show(reply: ChatReply) {
    setConversationId(reply.conversation_id);
    // With sources, the reply's closing "Source: <title>" line is shown as links instead.
    const text = reply.sources?.length ? reply.reply.replace(/\n*Source:[^\n]*\s*$/, "") : reply.reply;
    add("assistant", text, reply.sources);
    setPending(reply.pending_action);
  }

  function newChat() {
    setConversationId(null);
    setPending(null);
    setError(null);
    setDraft("");
    setLines([{ id: nextId.current++, who: "assistant", text: GREETING }]);
  }

  async function send(e: FormEvent) {
    e.preventDefault();
    const message = draft.trim();
    if (!message || busy || pending) return;
    setDraft("");
    setError(null);
    add("customer", message);
    setBusy(true);
    try {
      const body = conversationId ? { conversation_id: conversationId, message } : { message };
      show(await call<ChatReply>("/api/chat", { json: body }));
    } catch (err) {
      if (err instanceof ApiFailure && err.error.error_code === "CONVERSATION_NOT_FOUND") {
        setConversationId(null); // start afresh with the next message
      }
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function answer(confirm: boolean) {
    if (!conversationId || !pending || busy) return;
    setError(null);
    setBusy(true);
    try {
      const reply = await call<ChatReply>("/api/chat/confirm", {
        json: { conversation_id: conversationId, confirm },
      });
      add("note", `${confirm ? "Confirmed" : "Cancelled"}: ${pending.summary}`);
      show(reply);
      if (confirm) announceDataChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <button
        type="button"
        className="btn btn-primary chat-launcher"
        onClick={() => setOpen(true)}
        aria-expanded="false"
        aria-controls="chat-panel"
        data-testid="chat-open"
      >
        Help
      </button>
    );
  }

  return (
    <section id="chat-panel" className="chat" aria-label="Support assistant" data-testid="chat-panel">
      <header className="chat-head">
        <h2>Support assistant</h2>
        <button type="button" className="btn" onClick={newChat} disabled={busy} data-testid="chat-new">
          New chat
        </button>
        <button
          type="button"
          className="btn"
          onClick={() => setOpen(false)}
          aria-label="Close the support assistant"
          data-testid="chat-close"
        >
          Close
        </button>
      </header>

      <ol className="chat-lines" aria-live="polite" ref={listRef} data-testid="chat-messages">
        {lines.map((l) => (
          <li key={l.id} className={`chat-line chat-${l.who}`} data-testid={`chat-${l.who}`}>
            {l.text}
            {l.sources && l.sources.length > 0 && (
              <span className="chat-sources" data-testid="chat-sources">
                Source:{" "}
                {l.sources.map((src, i) => (
                  <span key={src.article_id}>
                    {i > 0 && ", "}
                    <Link href={`/help/${src.article_id}`} data-testid={`chat-source-${src.article_id}`}>
                      {src.title}
                    </Link>
                  </span>
                ))}
              </span>
            )}
          </li>
        ))}
        {busy && (
          <li className="chat-line chat-assistant muted" data-testid="chat-thinking">
            Thinking…
          </li>
        )}
      </ol>

      {error && (
        <p className="error chat-error" data-testid="chat-error">
          {error}
        </p>
      )}

      {pending ? (
        <div className="chat-pending" data-testid="chat-pending">
          <p>
            <strong>Action:</strong>{" "}
            <span data-testid="chat-pending-summary">{pending.summary}</span>
          </p>
          <div className="actions">
            <button
              type="button"
              className="btn"
              onClick={() => void answer(false)}
              disabled={busy}
              data-testid="chat-cancel"
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void answer(true)}
              disabled={busy}
              data-testid="chat-confirm"
            >
              Confirm
            </button>
          </div>
        </div>
      ) : (
        <form className="chat-form" onSubmit={send}>
          <label htmlFor="chat-input" className="sr-only">
            Your message
          </label>
          <textarea
            id="chat-input"
            ref={inputRef}
            rows={2}
            maxLength={2000}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                e.currentTarget.form?.requestSubmit();
              }
            }}
            placeholder="Ask about your cards or payments"
            disabled={busy}
            data-testid="chat-input"
          />
          <button
            type="submit"
            className="btn btn-primary"
            disabled={busy || !draft.trim()}
            data-testid="chat-send"
          >
            Send
          </button>
        </form>
      )}
    </section>
  );
}
