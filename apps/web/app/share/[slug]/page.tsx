"use client";
/** Anonymous visitor chat page for shared widget-agent links.
 *
 * Path: /chat/{share_slug} — anyone with this URL can chat with the
 * widget_agent that admin configured for the share. No login, no token
 * — the slug IS the credential, gated server-side by ``is_public``.
 *
 * Visitor id is a UUID v4 stored in localStorage so each browser keeps
 * its own conversation history. Sessions and messages are persisted on
 * the server just like the embed flow, but keyed by (widget_agent_id,
 * visitor_id) instead of (widget_token_id, visitor_id).
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { ArrowUp, Sparkles, StopCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { PhaseIndicator } from "@/components/chat/PhaseIndicator";
import type { ChatPhase } from "@jlmlh/shared-types";

type AgentInfo = {
  id: string;
  name: string;
  description: string | null;
  share_slug: string;
  /** When false, the backend skips persisting visitor messages and
   *  doesn't load prior history into the LLM context — each turn is
   *  independent. Currently unused on the frontend; the backend
   *  handles the gate, the type is here for forward-compat so admin
   *  can surface this info later without a TS round-trip. */
  history_enabled?: boolean;
};

type SessionInfo = {
  id: string;
  widget_agent_id: string;
  visitor_id: string;
  title: string;
  is_default: boolean;
};

type Message = {
  id: string;
  widget_session_id: string;
  role: "user" | "assistant" | "system" | "tool";
  content: string;
  tokens_in?: number | null;
  tokens_out?: number | null;
  created_at: string;
};

type UIMessage = Message & { pending?: boolean };

const VISITOR_KEY = "jlmlh.chat.visitor_id";

function getOrCreateVisitorId(): string {
  if (typeof window === "undefined") return "";
  let v = localStorage.getItem(VISITOR_KEY);
  if (!v) {
    v = crypto.randomUUID();
    localStorage.setItem(VISITOR_KEY, v);
  }
  return v;
}

function apiBase(): string {
  // Public chat uses the same /api/v1 path as the rest of the app;
  // configured via NEXT_PUBLIC_API_BASE at build time. The default
  // empty string lets Next route to its own origin when embedded in
  // the same domain.
  return process.env.NEXT_PUBLIC_API_BASE || "";
}

export default function PublicChatPage() {
  const params = useParams<{ slug: string }>();
  const slug = params?.slug ?? "";

  const [visitorId, setVisitorId] = useState("");
  const [agent, setAgent] = useState<AgentInfo | null>(null);
  const [agentError, setAgentError] = useState<string | null>(null);
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [messages, setMessages] = useState<UIMessage[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  // Tracks the canonical assistant message id once the server confirms
  // it via the `meta` event. Updates mid-stream so delta/step/done
  // handlers can still find the right bubble after the id changes.
  const assistantIdRef = useRef<string | null>(null);
  // Loading-animation phase. Mirrors the useChat hook's `phase` field so
  // the spinner above the streaming bubble always names what the agent
  // is currently doing (planning / deciding / calling a tool / etc.).
  // Same null convention: null = typewriter owns the bubble, no pill.
  const [phase, setPhase] = useState<ChatPhase | null>(null);
  const [phaseToolName, setPhaseToolName] = useState<string | null>(null);

  // --- Typewriter (matches PC-side useChat.ts) ----------------------------
  // Upstream sends deltas in bursts; without buffering, the bubble
  // renders the whole response at once and the "typing" UX vanishes.
  // Same model as useChat.ts / apps/widget/src/useTypewriter.ts: a
  // target ref holds the upstream's accumulated text, a 60 chars/sec
  // rAF tick reveals it, and ``streamingText`` state drives the visible
  // prefix. The persisted ``m.content`` only updates when the animation
  // catches up — so a refresh mid-stream still shows the complete
  // answer once the user reloads the page (history reload reads
  // ``m.content`` from the server, which now reflects the typewriter's
  // final state).
  //
  // ``queueFinalize`` defers the pending=false + content-write until
  // the rAF tick finishes revealing every queued char — otherwise the
  // bubble would snap from "typing..." to the full string the instant
  // the server emits ``done``, breaking the illusion.
  const targetRef = useRef("");
  const displayedLenRef = useRef(0);
  const rafRef = useRef<number | null>(null);
  const [streamingText, setStreamingText] = useState("");
  // Callback the rAF tick fires once displayedLen catches up to target.
  // Holds the work of marking the message persisted (pending=false,
  // content=targetRef.current). If the rAF has already finished (the
  // server was slow enough that we caught up before done arrived),
  // queueFinalize runs the work synchronously instead.
  const finalizeRef = useRef<(() => void) | null>(null);

  const cancelAnim = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
  }, []);

  useEffect(() => () => cancelAnim(), [cancelAnim]);

  const startAnim = useCallback(() => {
    if (rafRef.current !== null) return;  // already running
    let lastTime = -1;
    let accrued = 0;
    const tick = (now: number) => {
      if (lastTime < 0) lastTime = now;
      const dt = now - lastTime;
      lastTime = now;

      const target = targetRef.current;
      const displayed = displayedLenRef.current;
      if (displayed >= target.length) {
        rafRef.current = null;
        // Animation caught up — flush any deferred finalization.
        const finalize = finalizeRef.current;
        finalizeRef.current = null;
        if (finalize) finalize();
        return;
      }
      accrued += (dt * 60) / 1000;
      const reveal = Math.floor(accrued);
      accrued -= reveal;
      if (reveal > 0) {
        const nextLen = Math.min(target.length, displayed + reveal);
        displayedLenRef.current = nextLen;
        setStreamingText(target.slice(0, nextLen));
      }
      rafRef.current = requestAnimationFrame(tick);
    };
    rafRef.current = requestAnimationFrame(tick);
  }, []);

  // Queue the work of marking the assistant bubble persisted. If the
  // animation has already caught up to the upstream target, run
  // synchronously; otherwise the rAF tick calls it once displayedLen
  // reaches target.length.
  const queueFinalize = useCallback((finalContent: string) => {
    const finalize = () => {
      const msgId = assistantIdRef.current;
      if (msgId) {
        setMessages((prev) => prev.map((m) =>
          m.id === msgId ? { ...m, pending: false, content: finalContent } : m,
        ));
      }
      targetRef.current = "";
      displayedLenRef.current = 0;
      setStreamingText("");
      finalizeRef.current = null;
    };
    if (displayedLenRef.current >= targetRef.current.length) {
      finalize();
    } else {
      finalizeRef.current = finalize;
    }
  }, []);

  // Reset typewriter state for a fresh turn. Called from sendMessage
  // BEFORE the first SSE event arrives so prior content doesn't leak
  // into the new bubble's render.
  const resetTypewriter = useCallback(() => {
    cancelAnim();
    targetRef.current = "";
    displayedLenRef.current = 0;
    setStreamingText("");
    finalizeRef.current = null;
  }, [cancelAnim]);

  // 1) bootstrap visitor id + agent info on mount.
  useEffect(() => {
    setVisitorId(getOrCreateVisitorId());
  }, []);

  useEffect(() => {
    if (!slug) return;
    let alive = true;
    (async () => {
      try {
        const res = await fetch(`${apiBase()}/api/v1/public/chat/${slug}/agent`);
        if (!alive) return;
        if (res.status === 404) {
          setAgentError("链接已失效,或 agent 未开启公开访问");
          return;
        }
        if (!res.ok) {
          setAgentError(`加载失败 (${res.status})`);
          return;
        }
        const a: AgentInfo = await res.json();
        setAgent(a);
      } catch (e) {
        if (alive) setAgentError(String(e));
      }
    })();
    return () => { alive = false; };
  }, [slug]);

  // 2) get-or-create default session for this (agent, visitor).
  useEffect(() => {
    if (!agent || !visitorId) return;
    let alive = true;
    (async () => {
      const res = await fetch(
        `${apiBase()}/api/v1/public/chat/${slug}/sessions`,
        { method: "POST", headers: { "X-Visitor-Id": visitorId } },
      );
      if (!alive) return;
      if (!res.ok) return;
      const s: SessionInfo = await res.json();
      setSession(s);
    })();
    return () => { alive = false; };
  }, [agent, visitorId, slug]);

  // 3) load history when the session arrives.
  useEffect(() => {
    if (!session || !visitorId) return;
    let alive = true;
    (async () => {
      const res = await fetch(
        `${apiBase()}/api/v1/public/chat/${slug}/sessions/${session.id}/messages`,
        { headers: { "X-Visitor-Id": visitorId } },
      );
      if (!alive || !res.ok) return;
      const list: Message[] = await res.json();
      setMessages(list);
    })();
    return () => { alive = false; };
  }, [session, visitorId, slug]);

  // Autoscroll on new content. Dependency is the whole `messages` array
  // (not just .length) because SSE deltas mutate the last assistant
  // bubble's content in place — array length stays constant but the DOM
  // keeps growing. useLayoutEffect runs synchronously after DOM mutations
  // and *before* the browser paints, so we (a) read the up-to-date
  // scrollHeight without a deferred frame, and (b) beat the browser's
  // scroll-restoration pass on hard refresh — otherwise the page would
  // briefly snap to the top before our scroll runs.
  //
  // ``streamingText`` is also in the dep list because the typewriter
  // updates it on every rAF tick without touching ``messages`` —
  // otherwise the bubble would grow but the scroll wouldn't follow.
  useLayoutEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, streamingText]);

  async function sendMessage() {
    const content = input.trim();
    if (!content || !session || streaming) return;
    setInput("");
    const pendingId = `pending-${Date.now()}`;
    const userMsg: UIMessage = {
      id: pendingId,
      widget_session_id: session.id,
      role: "user",
      content,
      created_at: new Date().toISOString(),
    };
    const assistantId = `pending-assistant-${Date.now()}`;
    const assistantMsg: UIMessage = {
      id: assistantId,
      widget_session_id: session.id,
      role: "assistant",
      content: "",
      created_at: new Date().toISOString(),
      pending: true,
    };
    setMessages((prev) => [...prev, userMsg, assistantMsg]);
    assistantIdRef.current = assistantId;
    // Reset typewriter state so the new bubble starts from a clean
    // buffer. Without this, a previously-queued finalize callback from
    // a prior turn could fire mid-stream and corrupt this turn's
    // message content (the rAF would write to a stale ``m.id``).
    resetTypewriter();
    // Reset the loading indicator for the new turn. "thinking" is the
    // right initial label because the very first SSE event we get back
    // is `meta`, which doesn't tell us anything about what the agent is
    // doing — just that the server is alive and streaming.
    setPhase("thinking");
    setPhaseToolName(null);

    const ac = new AbortController();
    abortRef.current = ac;
    setStreaming(true);
    try {
      const res = await fetch(
        `${apiBase()}/api/v1/public/chat/${slug}/sessions/${session.id}/messages`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Visitor-Id": visitorId,
          },
          body: JSON.stringify({ content }),
          signal: ac.signal,
        },
      );
      if (!res.ok || !res.body) {
        throw new Error(`stream failed: ${res.status}`);
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        // SSE events are separated by blank lines; split defensively.
        for (const raw of buffer.split("\n\n")) {
          const trimmed = raw.replace(/^data:\s*/, "").trim();
          if (!trimmed) continue;
          buffer = "";
          let ev: {
            type: string;
            text?: string;
            message_id?: string;
            node?: string;
            tool?: string;
            call_id?: string;
          };
          try { ev = JSON.parse(trimmed); } catch { continue; }
          if (ev.type === "delta" && ev.text) {
            // Feed the typewriter buffer; do NOT touch ``m.content``
            // here. The bubble for the active stream renders
            // ``streamingText`` (the animated prefix) until the rAF
            // catches up to the full target, at which point
            // queueFinalize persists ``targetRef.current`` as the
            // bubble's content and clears the pending flag.
            //
            // If the animation is already running, the next rAF tick
            // picks up the new target length automatically. If not,
            // startAnim kicks off the loop.
            targetRef.current += ev.text;
            startAnim();
            // First text delta = typewriter takes over. Hide the phase
            // pill for the remainder of the turn; subsequent tool calls
            // re-introduce it via their own step/tool_call events.
            setPhase(null);
            setPhaseToolName(null);
          } else if (ev.type === "meta" && ev.message_id) {
            // Promote the assistant id once the server confirms it.
            // Update the ref *before* setMessages so subsequent events
            // (which may arrive in the same chunk) can find the bubble.
            const newId = ev.message_id;
            assistantIdRef.current = newId;
            setMessages((prev) => prev.map((m) =>
              m.id === assistantId ? { ...m, id: newId } : m,
            ));
          } else if (ev.type === "step") {
            // Same phase mapping as useChat — see comment there. The
            // public-chat surface doesn't render the StepTimeline, so
            // this is the only way visitors see what the agent is up to
            // before the first delta arrives.
            if (ev.node === "plan_node") setPhase("planning");
            else if (ev.node === "call_agent") setPhase("deciding");
            else if (ev.node === "dedup_and_dispatch") setPhase("dispatching");
            else if (ev.node === "call_tools") setPhase("returning");
            else if (ev.node === "force_finalize") setPhase("deciding");
          } else if (ev.type === "tool_call") {
            setPhase("calling");
            setPhaseToolName(ev.tool ?? null);
          } else if (ev.type === "tool_result") {
            setPhase("returning");
            // Keep phaseToolName so the indicator still names the tool.
          } else if (ev.type === "error") {
            // Mid-stream error: persist whatever the typewriter buffer
            // already holds so the user sees the partial response (not
            // an empty bubble), and fall back to the error message
            // only when nothing had been streamed yet.
            const partial = targetRef.current;
            queueFinalize(partial || `(错误:${ev.text ?? "unknown"})`);
          }
        }
      }
      // End of SSE stream (server closed or returned non-error
      // terminator): persist the typewriter buffer. queueFinalize
      // defers until the rAF catches up, so the user sees the full
      // typed-out text rather than a snap from "typing..." to the
      // complete response.
      queueFinalize(targetRef.current);
    } catch (e) {
      // AbortError: user clicked Stop (or component unmounted). Either
      // way we MUST clear the assistant bubble's `pending` flag — the
      // normal success path sets it to false, so without this branch
      // the bubble would render "…" forever after a stop. We also
      // persist the partial content so history reload shows whatever
      // the LLM had produced up to the stop point.
      if ((e as Error).name === "AbortError") {
        queueFinalize(targetRef.current);
        return;
      }
      queueFinalize(targetRef.current || `(错误:${String(e)})`);
    } finally {
      setStreaming(false);
      abortRef.current = null;
      setPhase(null);
      setPhaseToolName(null);
    }
  }

  function stop() {
    // User-initiated abort: tear down the in-flight SSE fetch. The
    // browser will surface an AbortError from the awaiting reader, the
    // catch block below catches it, and (per the fix there) we clear
    // the assistant bubble's pending flag so it stops rendering "…".
    // We don't need to clear abortRef here — the finally block does it.
    abortRef.current?.abort();
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  }

  if (agentError) {
    return (
      <main className="min-h-dvh flex items-center justify-center bg-muted/30 p-4">
        <div className="max-w-md text-center space-y-3">
          <h1 className="text-xl font-semibold">链接不可用</h1>
          <p className="text-sm text-muted-foreground">{agentError}</p>
          <Button asChild variant="outline" size="sm">
            <Link href="/">返回首页</Link>
          </Button>
        </div>
      </main>
    );
  }
  if (!agent) {
    return (
      <main className="min-h-dvh flex items-center justify-center text-muted-foreground">
        加载中…
      </main>
    );
  }

  return (
    <main className="h-dvh flex flex-col bg-background">
      <header className="border-b border-border/60 bg-background/80 backdrop-blur sticky top-0 z-10">
        <div className="max-w-3xl mx-auto px-4 py-3 flex items-center gap-3">
          <div className="h-9 w-9 rounded-full bg-primary/10 flex items-center justify-center shrink-0">
            <Sparkles className="h-4 w-4 text-primary" />
          </div>
          <div className="min-w-0">
            <h1 className="text-sm font-semibold truncate">{agent.name}</h1>
            {agent.description && (
              <p className="text-xs text-muted-foreground truncate">{agent.description}</p>
            )}
          </div>
        </div>
      </header>

      <div
        ref={scrollRef}
        className="flex-1 overflow-y-auto"
      >
        <div className="max-w-3xl mx-auto px-4 py-6 space-y-4">
          {messages.length === 0 && (
            <div className="text-center text-muted-foreground text-sm py-16">
              开始聊吧
            </div>
          )}
          {messages.map((m) => {
            // The bubble for the in-flight assistant message renders
            // the typewriter's animated prefix (``streamingText``)
            // instead of ``m.content`` (which stays empty until the
            // animation catches up). Other bubbles — history, user
            // input, already-finalized turns — render their own
            // ``m.content``.
            const isLiveStream = m.pending && m.id === assistantIdRef.current;
            const bubbleText = (() => {
              if (isLiveStream) {
                if (streamingText) return streamingText;
                if (phase != null) {
                  return <PhaseIndicator phase={phase} toolName={phaseToolName} />;
                }
                return "…";
              }
              // Persisted message.
              if (m.content) return m.content;
              // Edge case: empty content + still pending + has phase
              // (e.g. user navigated mid-stream and reloaded before
              // finalization). Show the phase pill so the bubble
              // doesn't look stuck on a blank line.
              if (m.pending && phase != null) {
                return <PhaseIndicator phase={phase} toolName={phaseToolName} />;
              }
              return "";
            })();
            return (
              <div key={m.id} className={m.role === "user" ? "flex justify-end" : "flex justify-start"}>
                <div
                  data-pending={m.pending ? "true" : undefined}
                  className={
                    m.role === "user"
                      ? "bg-primary text-primary-foreground px-4 py-2 rounded-2xl max-w-[80%] whitespace-pre-wrap text-sm"
                      : "bg-muted text-foreground px-4 py-2 rounded-2xl max-w-[80%] whitespace-pre-wrap text-sm"
                  }
                >
                  {bubbleText}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="border-t border-border/60 bg-background/80 backdrop-blur">
        <div className="max-w-3xl mx-auto px-4 py-3 flex items-end gap-2">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={streaming ? "生成中… (Enter 已禁用, 点击右侧停止)" : "输入消息… (Enter 发送, Shift+Enter 换行)"}
            rows={1}
            disabled={streaming || !session}
            className="flex-1 resize-none rounded-lg border border-border/60 bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 disabled:opacity-50 max-h-40"
          />
          {streaming ? (
            <Button
              size="icon"
              onClick={stop}
              aria-label="停止生成"
            >
              <StopCircle className="h-4 w-4" />
            </Button>
          ) : (
            <Button
              size="icon"
              onClick={sendMessage}
              disabled={!input.trim() || !session}
              aria-label="发送"
            >
              <ArrowUp className="h-4 w-4" />
            </Button>
          )}
        </div>
      </div>
    </main>
  );
}