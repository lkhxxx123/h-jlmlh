"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { streamChat } from "@/lib/api/chat";
import type {
  ChatPhase, Message, RagStep, SSEEvent, StepEvent, ToolCall,
} from "@jlmlh/shared-types";

// Fixed typewriter reveal rate. Upstream (MiniMax) sends deltas in bursts
// (~90 chars every second), which looks choppy if we render them verbatim.
// Instead, we buffer the full text in a ref and reveal characters at this
// fixed rate via requestAnimationFrame, decoupling the visual typewriter
// from the bursty delivery.
const CHARS_PER_SEC = 60;

interface UseChatOpts {
  conversationId: string;
  onMessagePersisted?: () => void;
}

export function useChat({ conversationId, onMessagePersisted }: UseChatOpts) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [streamingText, setStreamingText] = useState("");
  // Tool calls observed during the current streaming turn. Surfaced as
  // state so the streaming bubble can render them inline while the LLM
  // is still producing (or animating) text.
  const [streamingToolCalls, setStreamingToolCalls] = useState<ToolCall[]>([]);
  // RAG research progress. Null on plain-chat turns. The plan is the
  // full list of steps; per-step results fill in as step_end events
  // arrive, so the UI can show "step 1/3: searching KB... done" in
  // real time.
  const [ragPlan, setRagPlan] = useState<string[] | null>(null);
  const [ragSteps, setRagSteps] = useState<RagStep[] | null>(null);
  // Jlmlh control-loop breadcrumbs (call_agent / dedup / call_tools /
  // force_finalize). Appended as the graph nodes finish. Empty on RAG
  // turns where the chat graph runs as a sub-graph and its steps are
  // intentionally hidden behind the RAG plan card.
  const [streamingSteps, setStreamingSteps] = useState<StepEvent[]>([]);
  // Loading-animation phase. Null means "no spinner" — either the turn
  // hasn't started, or the LLM has already produced the first text delta
  // and the typewriter is taking over. ``phaseToolName`` is only set when
  // phase === "calling" | "returning" so the indicator can name the tool
  // that's currently being executed.
  const [phase, setPhase] = useState<ChatPhase | null>(null);
  const [phaseToolName, setPhaseToolName] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  // Full accumulated upstream text — what streamingText animates toward.
  const targetRef = useRef("");
  // How many characters of target are currently visible.
  const displayedLenRef = useRef(0);
  const rafRef = useRef<number | null>(null);
  // Token usage from the latest done event. Attached to the staged
  // persisted message so the bubble can show it in its footer.
  const usageRef = useRef<{ input: number; output: number } | null>(null);
  // When `done` arrives, the persisted message is staged here instead of
  // being added to `messages` immediately. We hold it until the animation
  // has caught up to the full target length, then swap the streaming
  // bubble for the persisted one — that way the user sees continuous
  // typewriter output all the way to the end instead of a snap.
  const pendingMsgRef = useRef<Message | null>(null);

  const cancelAnim = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
  }, []);

  useEffect(() => () => cancelAnim(), [cancelAnim]);

  // Commit the staged persisted message and tear down streaming state.
  // Called from the rAF tick once displayedLen catches up to target.
  const finalize = useCallback(() => {
    const msg = pendingMsgRef.current;
    if (!msg) return;
    pendingMsgRef.current = null;
    setMessages((m) => [...m, msg]);
    targetRef.current = "";
    displayedLenRef.current = 0;
    setStreamingToolCalls([]);
    setRagPlan(null);
    setRagSteps(null);
    setStreamingSteps([]);
    setPhase(null);
    setPhaseToolName(null);
    setStreaming(false);
  }, []);

  const startAnim = useCallback(() => {
    if (rafRef.current !== null) return;  // already running
    let lastTime = -1;
    let accrued = 0;  // fractional chars waiting to be revealed
    const tick = (now: number) => {
      if (lastTime < 0) lastTime = now;
      const dt = now - lastTime;
      lastTime = now;

      const target = targetRef.current;
      const displayed = displayedLenRef.current;

      if (displayed >= target.length) {
        // Caught up. If `done` already fired, swap streaming bubble for the
        // persisted one. Otherwise idle until the next delta grows target.
        rafRef.current = null;
        if (pendingMsgRef.current) finalize();
        return;
      }

      // Accumulate fractional chars from elapsed time, then reveal the
      // integer part.
      accrued += (dt * CHARS_PER_SEC) / 1000;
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
  }, [finalize]);

  const send = useCallback(async (content: string, model?: string) => {
    if (!content.trim() || streaming) return;
    const userMsg: Message = {
      id: crypto.randomUUID(),
      conversation_id: conversationId,
      role: "user",
      content,
      created_at: new Date().toISOString(),
    };
    setMessages((m) => [...m, userMsg]);
    setStreaming(true);
    setStreamingText("");
    setStreamingToolCalls([]);
    setRagPlan(null);
    setRagSteps(null);
    setStreamingSteps([]);
    // Start the loading animation. "thinking" is the right initial label
    // because the very first SSE event we get back is `meta`, which
    // doesn't tell us anything about what the agent is doing — just that
    // the server is alive and streaming. The handler below transitions
    // out of "thinking" on the first meaningful event.
    setPhase("thinking");
    setPhaseToolName(null);
    targetRef.current = "";
    displayedLenRef.current = 0;
    usageRef.current = null;
    pendingMsgRef.current = null;

    // Capture tool calls in a ref so the `done` handler can include them
    // in the persisted message without worrying about React state lag.
    const toolCallsRef: ToolCall[] = [];

    const ctrl = new AbortController();
    abortRef.current = ctrl;

    try {
      await streamChat(
        conversationId,
        { content, model },
        (e: SSEEvent) => {
          if (e.type === "delta") {
            targetRef.current += e.text;
            // First text delta = typewriter takes over. Hide the loading
            // indicator entirely; subsequent deltas keep the bubble
            // streaming without any phase label until `done` / `error`.
            setPhase(null);
            setPhaseToolName(null);
            startAnim();
          } else if (e.type === "tool_call") {
            const tc: ToolCall = {
              id: e.call_id,
              name: e.tool,
              args: e.args,
            };
            toolCallsRef.push(tc);
            setStreamingToolCalls([...toolCallsRef]);
            setPhase("calling");
            setPhaseToolName(e.tool);
          } else if (e.type === "tool_result") {
            const idx = toolCallsRef.findIndex((t) => t.id === e.call_id);
            if (idx >= 0) {
              toolCallsRef[idx] = { ...toolCallsRef[idx], result: e.result };
              setStreamingToolCalls([...toolCallsRef]);
            }
            // Tool has returned; the LLM is about to start its next
            // call_agent. We hold the spinner on "returning" so the user
            // sees a brief confirmation that the tool finished before
            // the LLM picks up again — without it, a fast tool can
            // look like a skip.
            setPhase("returning");
            // Keep phaseToolName so the indicator still names the tool.
          } else if (e.type === "plan") {
            // RAG agent: planner just produced a list of steps to execute.
            // Initialize the per-step list; the UI shows the plan first,
            // then fills in results as step_end events arrive.
            setRagPlan(e.steps);
            setRagSteps(e.steps.map((s, i) => ({ index: i, step: s })));
          } else if (e.type === "step_start") {
            setRagSteps((cur) => {
              if (!cur) return cur;
              return cur.map((s) =>
                s.index === e.index ? { ...s, result: undefined } : s,
              );
            });
          } else if (e.type === "step_end") {
            setRagSteps((cur) => {
              if (!cur) return cur;
              return cur.map((s) =>
                s.index === e.index ? { ...s, result: e.result } : s,
              );
            });
          } else if (e.type === "step") {
            // Jlmlh control-loop node finished. Append to the timeline;
            // the chat_agent graph fires one per node in the order they
            // ran, so the array IS the timeline.
            setStreamingSteps((cur) => [...cur, e]);
            // Phase labels what the user is *currently* waiting for, which
            // is always "the next node" once a node finishes. plan_node
            // → call_agent (planning), call_agent → dispatch or end
            // (deciding transition), dedup → call_tools (dispatching),
            // call_tools → call_agent (returning → next call_agent will
            // produce deltas), force_finalize → final call_agent
            // (deciding). phaseToolName is intentionally NOT cleared here
            // so the indicator keeps naming the tool that's still
            // wrapping up; the next tool_call event overwrites it.
            if (e.node === "plan_node") {
              setPhase("planning");
            } else if (e.node === "call_agent") {
              setPhase("deciding");
            } else if (e.node === "dedup_and_dispatch") {
              setPhase("dispatching");
            } else if (e.node === "call_tools") {
              setPhase("returning");
            } else if (e.node === "force_finalize") {
              setPhase("deciding");
            }
          } else if (e.type === "done") {
            // Backend has already persisted the assistant message; we just
            // stage it locally and let the animation play out. If the
            // response was short enough that animation already finished,
            // swap immediately.
            usageRef.current = e.usage ?? null;
            const finalText = targetRef.current;
            pendingMsgRef.current = {
              id: e.message_id,
              conversation_id: conversationId,
              role: "assistant",
              content: finalText,
              created_at: new Date().toISOString(),
              // Only attach tool_calls array if there were any. Keeps the
              // persisted-message shape clean for plain-chat turns.
              ...(toolCallsRef.length > 0 ? { tool_calls: toolCallsRef } : {}),
              ...(usageRef.current
                ? {
                    tokens_in: usageRef.current.input,
                    tokens_out: usageRef.current.output,
                  }
                : {}),
            };
            if (displayedLenRef.current >= finalText.length) {
              finalize();
            }
            onMessagePersisted?.();
          }
        },
        ctrl.signal,
      );
    } catch (e) {
      if ((e as Error).name !== "AbortError") {
        console.error("chat error", e);
      }
    } finally {
      abortRef.current = null;
      // Only force-clear if `done` never fired (error/abort). Otherwise
      // the rAF tick will finalize once the typewriter catches up.
      if (!pendingMsgRef.current) {
        cancelAnim();
        setStreamingToolCalls([]);
        setRagPlan(null);
        setRagSteps(null);
        setStreamingSteps([]);
        setPhase(null);
        setPhaseToolName(null);
        setStreaming(false);
      }
    }
  }, [conversationId, streaming, onMessagePersisted, startAnim, cancelAnim, finalize]);

  const stop = useCallback(() => {
    abortRef.current?.abort();
    cancelAnim();
    pendingMsgRef.current = null;
    targetRef.current = "";
    displayedLenRef.current = 0;
    setStreamingText("");
    setStreamingToolCalls([]);
    setRagPlan(null);
    setRagSteps(null);
    setStreamingSteps([]);
    setPhase(null);
    setPhaseToolName(null);
    setStreaming(false);
  }, [cancelAnim]);

  return {
    messages,
    setMessages,
    streaming,
    streamingText,
    streamingToolCalls,
    ragPlan,
    ragSteps,
    streamingSteps,
    phase,
    phaseToolName,
    send,
    stop,
  };
}
