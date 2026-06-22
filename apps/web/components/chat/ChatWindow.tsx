"use client";
import { useEffect, useRef } from "react";
import { AlertTriangle, Brain, CheckCircle2, Filter, ListChecks, Loader2, Sparkles, Wrench, Zap } from "lucide-react";
import { MessageBubble } from "./MessageBubble";
import { MessageInput } from "./MessageInput";
import { PhaseIndicator } from "./PhaseIndicator";
import type { ChatPhase, Message, RagStep, StepEvent, ToolCall } from "@jlmlh/shared-types";

interface Props {
  messages: Message[];
  streaming: boolean;
  streamingText: string;
  streamingToolCalls?: ToolCall[];
  /** RAG research plan. Only present on conversations routed to the RAG agent. */
  ragPlan?: string[] | null;
  /** Per-step results as the RAG agent makes progress. */
  ragSteps?: RagStep[] | null | undefined;
  /** Jlmlh control-loop breadcrumbs (one per chat_agent node that
   *  finished). Only set on plain-chat turns; hidden when the RAG plan
   *  card is visible because the chat graph then runs as a sub-graph
   *  whose steps would just be noise. */
  streamingSteps?: StepEvent[];
  /** Current turn phase — null once the first text delta has arrived
   *  and the typewriter has taken over. Drives the PhaseIndicator pill
   *  shown above the streaming bubble while we're still waiting. */
  phase?: ChatPhase | null;
  /** Tool name for "calling" / "returning" phases. */
  phaseToolName?: string | null;
  onSend: (text: string) => void;
  /** Aborts the in-flight LLM stream. Wired to a stop button that
   *  replaces the send button while `streaming=true`. */
  onStop?: () => void;
}

// Suggestions shown when there's no conversation yet. Clicking one sends
// it immediately so the user has a low-friction way to start.
const SUGGESTIONS: { title: string; prompt: string }[] = [
  { title: "自我介绍", prompt: "用 Markdown 介绍一下你能做什么" },
  { title: "写代码", prompt: "写一段 Python 快速排序代码，并解释原理" },
  { title: "讲个笑话", prompt: "讲一个程序员相关的笑话" },
  { title: "解释概念", prompt: "用通俗的语言解释什么是 RAG（检索增强生成）" },
];

function RagProgressCard({
  plan, steps, streaming,
}: {
  plan: string[];
  steps: RagStep[] | null | undefined;
  streaming: boolean;
}) {
  // Use steps when available (has the live result state), fall back to plan.
  // Type as RagStep[] explicitly so the row map can read .result without a
  // narrowing complaint — the fallback rows have result: undefined.
  const rows: RagStep[] =
    steps && steps.length > 0
      ? steps
      : plan.map((s, i) => ({ index: i, step: s, result: undefined }));
  return (
    <div className="rounded-lg border border-border/60 bg-muted/30 px-3 py-2.5 text-xs">
      <div className="mb-2 flex items-center gap-1.5 font-medium text-muted-foreground">
        <ListChecks className="h-3.5 w-3.5" />
        研究计划 ({rows.length} 步)
        {streaming && <Loader2 className="ml-1 h-3 w-3 animate-spin" />}
      </div>
      <ol className="space-y-1.5">
        {rows.map((s) => {
          const done = s.result !== undefined;
          return (
            <li key={s.index} className="flex items-start gap-2">
              <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border border-border/60 text-[10px] font-medium text-muted-foreground">
                {s.index + 1}
              </span>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5">
                  {done ? (
                    <CheckCircle2 className="h-3 w-3 shrink-0 text-emerald-500" />
                  ) : streaming ? (
                    <Loader2 className="h-3 w-3 shrink-3 animate-spin text-muted-foreground" />
                  ) : (
                    <span className="h-3 w-3" />
                  )}
                  <span className={done ? "" : "text-muted-foreground"}>{s.step}</span>
                </div>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/** Per-node icon for the jlmlh step timeline. Stays consistent with
 *  the rest of the chat UI (Wrench / Sparkles etc.). */
function stepIcon(node: StepEvent["node"]) {
  switch (node) {
    case "plan_node":        return <ListChecks className="h-3 w-3" />;
    case "call_agent":       return <Brain className="h-3 w-3" />;
    case "dedup_and_dispatch": return <Filter className="h-3 w-3" />;
    case "call_tools":       return <Wrench className="h-3 w-3" />;
    case "force_finalize":   return <Zap className="h-3 w-3" />;
  }
}

/** Human-readable detail for a step. Returned as a separate string so
 *  the row layout can dim the label and emphasise the detail. */
function stepDetail(step: StepEvent): { text: string; warn: boolean } {
  switch (step.node) {
    case "plan_node": {
      // Planner chose a subset (or empty = skip). Show the reasoning if
      // present so the user understands *why* the jlmlh routed this way.
      const chosen = step.tools ?? [];
      const picked = chosen.length > 0 ? chosen.join(", ") : "跳过工具";
      const why = step.reasoning ? ` — ${step.reasoning}` : "";
      return { text: `${picked}${why}`, warn: false };
    }
    case "call_agent": {
      // step_count is 0-indexed; +1 makes it 1-indexed for display.
      const turn = (step.step ?? 0) + 1;
      return { text: `第 ${turn} 轮`, warn: false };
    }
    case "dedup_and_dispatch": {
      if (step.stuck) {
        return { text: `全部重复，强制收尾`, warn: true };
      }
      const kept = step.kept ?? 0;
      const dropped = step.dropped ?? 0;
      const droppedPart = dropped > 0 ? `（过滤 ${dropped} 个重复）` : "";
      return { text: `${kept} 个新工具${droppedPart}`, warn: false };
    }
    case "call_tools": {
      const names = step.tools ?? [];
      const text = names.length > 0 ? names.join(", ") : "无工具";
      return { text, warn: (step.errors ?? 0) > 0 };
    }
    case "force_finalize": {
      const reason =
        step.reason === "max_steps" ? "步骤上限" :
        step.reason === "max_errors" ? "错误过多" :
        "预算耗尽";
      return { text: reason, warn: true };
    }
  }
}

function StepTimeline({ steps, streaming }: { steps: StepEvent[]; streaming: boolean }) {
  if (steps.length === 0) return null;
  return (
    <div className="rounded-lg border border-border/60 bg-muted/30 px-3 py-2.5 text-xs">
      <div className="mb-2 flex items-center gap-1.5 font-medium text-muted-foreground">
        <Brain className="h-3.5 w-3.5" />
        执行步骤
        {streaming && <Loader2 className="ml-1 h-3 w-3 animate-spin" />}
      </div>
      <ol className="space-y-1.5">
        {steps.map((step, i) => {
          const isLast = i === steps.length - 1;
          const detail = stepDetail(step);
          return (
            <li key={`${step.node}-${i}`} className="flex items-start gap-2">
              <div className="mt-0.5 shrink-0 text-muted-foreground">
                {stepIcon(step.node)}
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5">
                  {isLast && streaming ? (
                    <Loader2 className="h-3 w-3 shrink-0 animate-spin text-muted-foreground" />
                  ) : (
                    <CheckCircle2 className="h-3 w-3 shrink-0 text-emerald-500" />
                  )}
                  <span className="text-muted-foreground">{step.label}</span>
                  <span className={detail.warn ? "text-amber-600 dark:text-amber-400" : ""}>
                    {detail.text}
                  </span>
                </div>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

export function ChatWindow({
  messages, streaming, streamingText, streamingToolCalls,
  ragPlan, ragSteps, streamingSteps,
  phase, phaseToolName,
  onSend, onStop,
}: Props) {
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // `behavior: "auto"` (instant) during streaming — smooth scroll is a
    // 200-300ms animation, and triggering it on every delta (potentially
    // 30+/sec) just makes the browser fight itself. After streaming we
    // can afford the prettier smooth scroll for the final settle.
    endRef.current?.scrollIntoView({ behavior: streaming ? "auto" : "smooth" });
  }, [messages, streamingText, streaming, ragSteps, streamingSteps, phase]);

  const isEmpty = messages.length === 0 && !streaming;
  const showRagCard = streaming && ragPlan && ragPlan.length > 0;
  // Jlmlh step timeline is suppressed on RAG turns — the chat graph
  // runs as a sub-graph per plan step there, so its breadcrumbs would
  // be noise next to the higher-level plan card.
  const showStepsCard = streaming && !showRagCard && (streamingSteps?.length ?? 0) > 0;
  // Phase pill is shown above the streaming bubble for the entire window
  // BEFORE the first text delta arrives, AND during tool-call waits in
  // the middle of a turn (after a delta has started). useChat nulls
  // `phase` on the first delta, so during a plain chat turn the pill
  // disappears the moment the typewriter starts.
  const showPhasePill = streaming && phase != null;
  // Hide the empty assistant bubble while no text has streamed yet — the
  // PhaseIndicator already conveys "I'm working", an empty bubble next to
  // it would just be visual noise. Once streamingText has any character
  // we re-enable the bubble so the typewriter has a target.
  const showLiveBubble = streaming && (streamingText.length > 0 || !showPhasePill);

  return (
    // Grid: scrollable messages on top row, pinned input on bottom row.
    // Both children get exactly the space they need; the message area
    // scrolls independently so the input never disappears.
    <div className="grid h-full grid-rows-[1fr_auto]">
      <div className="min-h-0 overflow-y-auto">
        {isEmpty ? (
          // Empty state — centered welcome + suggestion chips. Constrained
          // to the same max width as conversation content so it stays
          // visually aligned once the first message arrives.
          <div className="mx-auto flex h-full w-full max-w-4xl flex-col items-center justify-center gap-8 px-4 py-8 text-center">
            <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-primary text-primary-foreground shadow-sm">
              <Sparkles className="h-7 w-7" />
            </div>
            <div className="space-y-2">
              <h1 className="text-2xl font-semibold tracking-tight">
                有什么可以帮你？
              </h1>
              <p className="text-sm text-muted-foreground">
                直接在下方输入，或选一个示例开始
              </p>
            </div>
            <div className="grid w-full max-w-2xl grid-cols-1 gap-2 sm:grid-cols-2">
              {SUGGESTIONS.map((s) => (
                <button
                  key={s.title}
                  onClick={() => onSend(s.prompt)}
                  className="group rounded-xl border border-border/60 bg-background px-4 py-3 text-left transition-colors hover:border-primary/40 hover:bg-muted/60"
                >
                  <div className="text-sm font-medium">{s.title}</div>
                  <div className="mt-0.5 line-clamp-1 text-xs text-muted-foreground">
                    {s.prompt}
                  </div>
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="mx-auto w-full max-w-4xl space-y-8 px-4 py-8">
            {messages.map((m) => <MessageBubble key={m.id} msg={m} />)}
            {showRagCard && (
              <RagProgressCard
                plan={ragPlan}
                steps={ragSteps}
                streaming={streaming}
              />
            )}
            {showStepsCard && (
              <StepTimeline steps={streamingSteps!} streaming={streaming} />
            )}
            {showPhasePill && (
              // The pill stands in for the bubble while no text has
              // streamed yet. After the first delta, the bubble takes
              // over and the pill flips to null in the hook.
              <div className="flex gap-3">
                <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground">
                  <Sparkles className="h-3.5 w-3.5" />
                </div>
                <div className="min-w-0 flex-1 pt-0.5">
                  <PhaseIndicator phase={phase} toolName={phaseToolName ?? null} />
                </div>
              </div>
            )}
            {showLiveBubble && (
              // `live` switches to the cheap render path — plain text, no
              // markdown re-parse, no syntax highlighting per token.
              <MessageBubble
                msg={{
                  role: "assistant",
                  content: streamingText,
                  ...(streamingToolCalls && streamingToolCalls.length > 0
                    ? { tool_calls: streamingToolCalls }
                    : {}),
                }}
                live
              />
            )}
            <div ref={endRef} />
          </div>
        )}
      </div>
      <div className="mx-auto w-full max-w-4xl px-4 pb-4">
        <MessageInput onSend={onSend} streaming={streaming} onStop={onStop} />
      </div>
    </div>
  );
}
