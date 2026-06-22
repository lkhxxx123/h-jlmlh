import { useEffect, useRef, useState } from "react";
import { ArrowUp } from "./icons";
import type { UIMessage } from "./types";
import type { WidgetClient } from "./api";
import type { SSEEvent } from "./types";
import { useTypewriter } from "./useTypewriter";

interface Props {
  client: WidgetClient;
  greeting?: string;
  onClose?: () => void;
}

/**
 * Simplified chat surface — one bubble column, one input row. No
 * session list / sidebar / rag planner. Visitors get a single rolling
 * conversation that the server ties to (token, visitor).
 */
export function ChatPanel({ client, greeting, onClose }: Props) {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<UIMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [bootError, setBootError] = useState<string | null>(null);
  // Message id of the assistant message currently streaming. The Bubble
  // for that id renders the typewriter's animated prefix instead of the
  // raw ``msg.content`` (which stays empty until the stream finalizes).
  // Null when no stream is active.
  const [activeStreamId, setActiveStreamId] = useState<string | null>(null);
  const [displayed, controls] = useTypewriter();
  const scrollRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  // Bootstrap: get-or-create the default session, then load its history.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const sess = await client.getOrCreateDefaultSession();
        if (cancelled) return;
        setSessionId(sess.id);
        const hist = await client.listMessages(sess.id);
        if (cancelled) return;
        setMessages(
          hist
            .filter((m) => m.role === "user" || m.role === "assistant")
            .map((m) => ({
              id: m.id,
              role: m.role as "user" | "assistant",
              content: m.content,
            })),
        );
      } catch (e) {
        if (!cancelled) setBootError((e as Error).message);
      }
    })();
    return () => { cancelled = true; };
  }, [client]);

  // Auto-scroll to bottom on new content.
  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages]);

  // Auto-scroll while the typewriter is revealing characters — the
  // messages state is stable during streaming (final content is only
  // persisted on done/error), so the [messages] effect above won't
  // fire. Without this, the bubble grows but the scroll doesn't
  // follow.
  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [displayed]);

  async function send(text: string) {
    if (!sessionId || busy) return;
    const trimmed = text.trim();
    if (!trimmed) return;

    const userMsg: UIMessage = {
      id: `u_${Date.now()}`,
      role: "user",
      content: trimmed,
    };
    const aiMsg: UIMessage = {
      id: `a_${Date.now()}`,
      role: "assistant",
      content: "",
      streaming: true,
    };
    setMessages((prev) => [...prev, userMsg, aiMsg]);
    setInput("");
    setBusy(true);
    // Mark this aiMsg as the active stream and reset the typewriter
    // so the Bubble for aiMsg renders the animated prefix from here
    // on. ``msg.content`` stays empty during the stream — we only
    // persist the final text in the done/error/catch path below, so
    // the buffered target text isn't lost.
    setActiveStreamId(aiMsg.id);
    controls.reset();

    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      await client.streamMessage(
        sessionId,
        { content: trimmed },
        (ev: SSEEvent) => applyEvent(aiMsg.id, ev),
        ctrl.signal,
      );
    } catch (e) {
      // AbortError is the user closing the panel — silent. Persist
      // whatever the typewriter had already revealed so the bubble
      // doesn't revert to empty on remount / history reload.
      const isAbort = (e as Error).name === "AbortError";
      const finalText = controls.getTarget();
      setMessages((prev) => prev.map((m) =>
        m.id === aiMsg.id
          ? {
              ...m,
              content: isAbort
                ? finalText
                : (finalText || `[error] ${(e as Error).message}`),
              streaming: false,
            }
          : m,
      ));
    } finally {
      setBusy(false);
      abortRef.current = null;
      setActiveStreamId(null);
      controls.reset();
    }
  }

  function applyEvent(targetId: string, ev: SSEEvent) {
    switch (ev.type) {
      case "delta":
        // Feed the typewriter buffer; do NOT touch ``messages`` state
        // here. The Bubble for the active stream re-renders from the
        // typewriter's ``displayed`` value via the [displayed] effect
        // + activeStreamId prop wiring. Persisting to ``msg.content``
        // mid-stream would defeat the typewriter (the user would see
        // the full burst at once).
        controls.append(ev.text);
        break;
      case "done":
      case "error": {
        const finalText = controls.getTarget();
        setMessages((prev) => prev.map((m) =>
          m.id === targetId
            ? {
                ...m,
                content: ev.type === "error" && !finalText
                  ? `[${ev.code}] ${ev.message}`
                  : finalText,
                streaming: false,
              }
            : m,
        ));
        setActiveStreamId(null);
        controls.reset();
        break;
      }
      // Other event types (meta, tool_call, tool_result, step, plan,
      // step_start, step_end) are intentionally ignored at MVP — the
      // widget surface shows plain prose, not the jlmlh control loop.
      default:
        break;
    }
  }

  return (
    <div className="chw-root flex h-full flex-col bg-white">
      {/* Header */}
      <div className="flex items-center justify-between border-b px-4 py-2.5">
        <div className="text-sm font-medium">在线客服</div>
        {onClose && (
          <button
            onClick={onClose}
            aria-label="关闭"
            className="rounded p-1 text-slate-500 hover:bg-slate-100"
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M18 6 6 18M6 6l12 12" />
            </svg>
          </button>
        )}
      </div>

      {/* Messages */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto px-4 py-3 space-y-3">
        {bootError && (
          <div className="rounded bg-red-50 px-3 py-2 text-xs text-red-700">
            连接失败：{bootError}
          </div>
        )}
        {!bootError && messages.length === 0 && (
          <div className="text-center text-xs text-slate-500 py-8">
            {greeting || "你好，请问有什么可以帮您？"}
          </div>
        )}
        {messages.map((m) => (
          <Bubble
            key={m.id}
            msg={m}
            // Pass the animated prefix only to the bubble for the
            // currently-streaming assistant message. Other bubbles
            // (history, user input, finalized turns) render their
            // own ``msg.content`` so a stream replay doesn't fight
            // with persisted content.
            displayed={m.id === activeStreamId ? displayed : undefined}
          />
        ))}
      </div>

      {/* Input */}
      <form
        onSubmit={(e) => { e.preventDefault(); send(input); }}
        className="flex items-end gap-2 border-t px-3 py-2"
      >
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send(input);
            }
          }}
          rows={1}
          placeholder="输入消息…"
          disabled={busy || !!bootError}
          className="max-h-32 min-h-[1.5rem] flex-1 resize-none rounded border border-slate-200 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none disabled:opacity-50"
        />
        <button
          type="submit"
          disabled={busy || !input.trim()}
          aria-label="发送"
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-blue-600 text-white disabled:opacity-50"
        >
          <ArrowUp />
        </button>
      </form>
    </div>
  );
}

function Bubble({ msg, displayed }: { msg: UIMessage; displayed?: string }) {
  if (msg.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[80%] whitespace-pre-wrap rounded-2xl bg-slate-100 px-3 py-2 text-sm text-slate-900">
          {msg.content}
        </div>
      </div>
    );
  }
  // ``displayed`` is the typewriter's animated prefix; when undefined
  // (history, finalized turn), fall back to ``msg.content``. The
  // leading "…" while ``displayed === ""`` mirrors the previous UX
  // (showed a cursor while waiting for the first delta).
  const text = displayed ?? msg.content;
  return (
    <div className="flex gap-2">
      <div className="mt-1 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-blue-600 text-white text-[10px]">
        AI
      </div>
      <div className="min-w-0 flex-1 whitespace-pre-wrap text-sm text-slate-900">
        {text || (msg.streaming ? "…" : "")}
      </div>
    </div>
  );
}