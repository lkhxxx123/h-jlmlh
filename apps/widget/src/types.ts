// Re-export the shared wire types from the monorepo. The widget bundle
// only needs the subset that travels through SSE — keep imports narrow
// so the IIFE bundle stays small.
export type {
  SSEEvent,
  SendMessageRequest,
  ToolCall,
  Message as BaseMessage,
  StepEvent,
} from "@jlmlh/shared-types";

// Widget-specific shapes — mirrors apps/api/app/schemas/widget.py.
// Defined locally so the widget has zero runtime dep on the API package.
export interface WidgetSession {
  id: string;
  widget_token_id: string;
  visitor_id: string;
  title: string;
  is_default: boolean;
  created_at: string;
  updated_at: string;
}

export interface WidgetMessage {
  id: string;
  widget_session_id: string;
  role: "user" | "assistant" | "system" | "tool";
  content: string;
  tool_calls: unknown[] | null;
  tool_call_id: string | null;
  tokens_in: number | null;
  tokens_out: number | null;
  created_at: string;
}

/** A message in the local UI state — user/assistant bubbles plus a
 *  transient "streaming" assistant bubble kept in `content` until the
 *  `done` event arrives. */
export interface UIMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  streaming?: boolean;
}

/** Public configuration surface for `ChatWidget.mount({...})`. */
export interface MountOptions {
  /** The widget token plaintext from the admin panel. */
  token: string;
  /** Mount strategy — defaults to "floating". */
  mount?: "floating" | "inline" | "mobile";
  /**
   * Inline mount target. Required for `mount: "inline"`; ignored for
   * the other modes. Accepts a CSS selector or an HTMLElement.
   */
  target?: string | HTMLElement;
  /** Override the API base URL (default: same origin). */
  apiBase?: string;
  /** Initial greeting message shown in the empty bubble. */
  greeting?: string;
  /**
   * Floating-only: skip the bubble step and render the panel open on
   * mount. Useful for testing or when the host page already has its
   * own trigger UI (no need to show the bubble at all).
   */
  initialOpen?: boolean;
}