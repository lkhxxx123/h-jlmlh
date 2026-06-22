import type { Role } from "./auth.js";

export interface Conversation {
  id: string;
  title: string;
  model: string;
  system_prompt: string | null;
  created_at: string;
  updated_at: string;
}

export interface ConversationCreate {
  title?: string;
  model?: string;
  system_prompt?: string | null;
}

export interface ToolCall {
  id: string;
  name: string;
  args: Record<string, unknown>;
  /** Filled in when the matching tool_result event arrives. Undefined while the tool is still running. */
  result?: unknown;
}

export interface Message {
  id: string;
  conversation_id: string;
  role: Role;
  content: string;
  tool_calls?: ToolCall[];
  tool_call_id?: string;
  /** Token usage for this assistant message. null for non-assistant or
   * older messages predating the jlmlh upgrade. */
  tokens_in?: number | null;
  tokens_out?: number | null;
  created_at: string;
}

/** RAG research step, surfaced to the UI as a progress card. */
export interface RagStep {
  index: number;
  step: string;
  result?: string;
}

/** Plan emitted by the RAG planner before any tools are called. */
export interface RagPlan {
  steps: string[];
}

/** Jlmlh step — one per node completion in the chat StateGraph.
 *  Rendered as a vertical breadcrumb so the user can see where the
 *  agent is in its control loop (plan / think / dedup / execute / force-finalize). */
export interface StepEvent {
  type: "step";
  node: "plan_node" | "call_agent" | "dedup_and_dispatch" | "call_tools" | "force_finalize";
  label: string;
  /** Current step_count from the jlmlh state at the moment this node
   *  finished. 0-indexed cycle number; +1 makes it human-friendly. */
  step?: number;
  /** dedup_and_dispatch: how many tool calls survived the dedup filter. */
  kept?: number;
  /** dedup_and_dispatch: how many tool calls were filtered as duplicates. */
  dropped?: number;
  /** dedup_and_dispatch: every tool call was a duplicate → tripping the
   *  final-response wire. UI shows this as a warning. */
  stuck?: boolean;
  /** call_tools: names of tools that actually ran this cycle. */
  /** plan_node: subset of tools the planner chose for the first hop
   *  (empty when the planner decided to skip tools entirely). */
  tools?: string[];
  /** call_tools: cumulative error count from the jlmlh state. */
  errors?: number;
  /** force_finalize: which budget was exhausted. */
  reason?: "max_steps" | "max_errors" | "budget_exhausted";
  /** plan_node: one-sentence explanation from the planner. UI surfaces
   *  this as the row subtitle so the user can see why a tool was chosen. */
  reasoning?: string;
}

export type SSEEvent =
  | { type: "meta"; message_id: string; model: string }
  | { type: "delta"; text: string }
  | { type: "tool_call"; tool: string; args: Record<string, unknown>; call_id: string }
  | { type: "tool_result"; call_id: string; result: unknown }
  | { type: "plan"; steps: string[] }
  | { type: "step_start"; index: number; step: string }
  | { type: "step_end"; index: number; result: string }
  | StepEvent
  | { type: "done"; message_id: string; usage?: { input: number; output: number } }
  | { type: "error"; code: string; message: string };

/**
 * 当前 assistant turn 在哪个阶段。描述"现在正在等/正在发生什么"，
 * 是 chat_agent 节点**完成**事件 emit 之后、**下一个**节点开始时的状态。
 *
 * 阶段推进（与 chat_agent.py 节点顺序一致，step 事件是过去时）：
 *   流起始 / 首个 SSE 之前       → "thinking"      （等 server 第一个 meta / step）
 *   meta 后 + 仍无 step          → "thinking"      （meta 到了，下个 event 是 step）
 *   step plan_node 完成          → "planning"      （规划刚结束；下一节点 call_agent 立刻开始 → 切到 deciding）
 *   step call_agent + 有 tool_calls → "dispatching" （下一节点 dedup_and_dispatch）
 *   step dedup_and_dispatch 完成 → "dispatching"   （call_tools 还没 emit tool_call）
 *   tool_call event              → "calling"       （toolName 由 phaseToolName 携带）
 *   tool_result event            → "returning"     （下一节点 call_agent 之前短暂停留）
 *   step call_tools 完成         → "deciding"      （回到 call_agent）
 *   step force_finalize 完成     → "deciding"      （最后一轮 call_agent）
 *   step call_agent + 无 tool_calls → "thinking"   （等 delta 或 done）
 *   首个 delta event             → null            （spinner 让位 typewriter）
 *   done / error                 → null            （turn 结束）
 */
export type ChatPhase =
  | "thinking"
  | "planning"
  | "deciding"
  | "dispatching"
  | "calling"
  | "returning";

/** 工具名，仅在 phase === "calling" | "returning" 时携带；
 *  其他阶段为 null（label 用静态文案，不显示具体工具名）。 */
export interface ChatPhaseState {
  phase: ChatPhase;
  toolName: string | null;
}

export interface SendMessageRequest {
  content: string;
  model?: string;
}
