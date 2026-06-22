"use client";
import { Brain, ListChecks, Loader2, Sparkles, Wrench } from "lucide-react";
import type { ChatPhase } from "@jlmlh/shared-types";

interface Props {
  /** Current turn phase. When null, the component renders nothing. */
  phase: ChatPhase | null;
  /** Tool name for "calling" / "returning" phases; null otherwise. */
  toolName: string | null;
}

/**
 * Spinner + label shown above the streaming bubble while the assistant
 * turn is in progress but no text delta has arrived yet. Renders the
 * ChatGPT / Claude.ai pattern: a single inline pill with a rotating
 * icon, a verb describing what the agent is doing, and (for tool
 * phases) the specific tool name so the user can see what's running.
 *
 * The whole component is null when ``phase`` is null — that's the
 * switch the bubble's typewriter flips when the first delta arrives.
 */
export function PhaseIndicator({ phase, toolName }: Props) {
  if (!phase) return null;
  const { icon, label } = phaseToVisual(phase, toolName);
  return (
    <div
      role="status"
      aria-live="polite"
      className="inline-flex items-center gap-1.5 rounded-full border border-border/60 bg-muted/40 px-2.5 py-1 text-xs text-muted-foreground"
    >
      <span className="relative flex h-3.5 w-3.5 items-center justify-center">
        {/* Two layers: the phase-specific icon sits in the corner, the
            Loader2 (always spinning) sits centered. The static icon tells
            the user *what* is happening; the spinner is the universal
            "still working" cue. Stack rather than swap so the user gets
            both at a glance without the icon flickering on each phase
            change. */}
        <Loader2 className="h-3.5 w-3.5 animate-spin" />
        <span className="absolute -bottom-0.5 -right-0.5 text-foreground/70">
          {icon}
        </span>
      </span>
      <span>{label}</span>
    </div>
  );
}

function phaseToVisual(phase: ChatPhase, toolName: string | null) {
  switch (phase) {
    case "thinking":
      return {
        icon: <Brain className="h-2 w-2" />,
        label: "正在思考…",
      };
    case "planning":
      return {
        icon: <ListChecks className="h-2 w-2" />,
        label: "正在规划工具…",
      };
    case "deciding":
      return {
        icon: <Sparkles className="h-2 w-2" />,
        label: "LLM 决策中…",
      };
    case "dispatching":
      return {
        icon: <Wrench className="h-2 w-2" />,
        label: "准备调用工具…",
      };
    case "calling":
      return {
        icon: <Wrench className="h-2 w-2" />,
        label: toolName ? `正在调用 ${toolName}…` : "正在调用工具…",
      };
    case "returning":
      return {
        icon: <Wrench className="h-2 w-2" />,
        label: toolName ? `等待 ${toolName} 返回…` : "等待工具返回…",
      };
  }
}
