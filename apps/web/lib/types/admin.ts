/** Admin panel types — mirrors the Pydantic schemas in apps/api/app/schemas/admin.py. */

export interface McpServerEnvVar {
  name: string;
  value: string;
}

export interface McpServer {
  id: string;
  name: string;
  description: string | null;
  transport: "stdio" | "sse" | "http" | "streamable_http";
  command: string | null;
  args: string[] | null;
  // Server returns env var NAMES only — never plaintext values
  env_names: string[];
  url: string | null;
  headers: Record<string, string> | null;
  enabled: boolean;
  health_status: string;
  created_at: string;
  updated_at: string;
}

export interface McpServerCreate {
  name: string;
  description?: string | null;
  transport: "stdio" | "sse" | "http" | "streamable_http";
  command?: string | null;
  args?: string[] | null;
  env?: McpServerEnvVar[] | null;
  url?: string | null;
  headers?: Record<string, string> | null;
  enabled?: boolean;
}

export interface McpServerUpdate {
  name?: string | null;
  description?: string | null;
  transport?: "stdio" | "sse" | "http" | "streamable_http";
  command?: string | null;
  args?: string[] | null;
  env?: McpServerEnvVar[] | null;
  url?: string | null;
  headers?: Record<string, string> | null;
  enabled?: boolean | null;
}

export interface KnowledgeBase {
  id: string;
  name: string;
  description: string | null;
  api_url: string;
  // Server returns presence flag only — never plaintext key
  has_api_key: boolean;
  response_format: string;
  enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeBaseCreate {
  name: string;
  description?: string | null;
  api_url: string;
  api_key?: string | null;
  response_format?: string;
  enabled?: boolean;
}

export interface KnowledgeBaseUpdate {
  name?: string | null;
  description?: string | null;
  api_url?: string;
  api_key?: string | null;
  response_format?: string;
  enabled?: boolean | null;
}

export interface AgentTemplate {
  id: string;
  name: string;
  description: string | null;
  system_prompt: string | null;
  model: string | null;
  knowledge_base_id: string | null;
  enabled: boolean;
  // Empty list = "use all enabled LLM sources" (global pool); non-empty
  // = restrict per-turn sticky distribution to exactly these sources.
  llm_source_ids: string[];
  mcp_server_ids: string[];
  config: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
}

export interface AgentTemplateCreate {
  name: string;
  description?: string | null;
  system_prompt?: string | null;
  model?: string | null;
  knowledge_base_id?: string | null;
  enabled?: boolean;
  llm_source_ids?: string[];
  mcp_server_ids?: string[];
  config?: Record<string, unknown> | null;
}

export interface AgentTemplateUpdate {
  name?: string | null;
  description?: string | null;
  system_prompt?: string | null;
  model?: string | null;
  knowledge_base_id?: string | null;
  enabled?: boolean | null;
  llm_source_ids?: string[];
  mcp_server_ids?: string[];
  config?: Record<string, unknown> | null;
}

export interface McpServerTestResult {
  ok: boolean;
  tool_count: number;
  tool_names: string[];
  latency_ms: number;
  error: string | null;
}

// ----- LLM Sources -----

export interface LlmSource {
  id: string;
  name: string;
  provider: "openai" | "anthropic";
  base_url: string | null;
  default_model: string | null;
  weight: number;
  enabled: boolean;
  // api_key is NEVER returned — only a presence flag.
  has_api_key: boolean;
  // Health stats (read-only, written by the router).
  success_count: number;
  failure_count: number;
  consecutive_failures: number;
  last_success_at: string | null;
  last_failure_at: string | null;
  circuit_open_until: string | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface LlmSourceCreate {
  name: string;
  provider: "openai" | "anthropic";
  api_key?: string | null;
  base_url?: string | null;
  default_model?: string | null;
  weight?: number;
  enabled?: boolean;
}

export interface LlmSourceUpdate {
  name?: string | null;
  provider?: "openai" | "anthropic" | null;
  api_key?: string | null;
  base_url?: string | null;
  default_model?: string | null;
  weight?: number | null;
  enabled?: boolean | null;
  reset_health?: boolean | null;
}

export interface LlmSourceTestResult {
  ok: boolean;
  latency_ms: number;
  model_used: string | null;
  error: string | null;
}

export interface KnowledgeBaseTestResult {
  ok: boolean;
  status_code: number;
  latency_ms: number;
  error: string | null;
}

// ----- Widget Agents -----

/**
 * Independent agent config for the embeddable widget. Mirrors
 * `AgentTemplate` in shape but is its own resource so widget visitors
 * get a config surface that doesn't drift when an admin edits the
 * shared template.
 */
export interface WidgetAgent {
  id: string;
  name: string;
  description: string | null;
  system_prompt: string | null;
  model: string | null;
  knowledge_base_id: string | null;
  enabled: boolean;
  /** Public-share flag — when true the agent is reachable at
   *  ``/chat/{share_slug}`` without any token. */
  is_public: boolean;
  /** URL-safe identifier for the share link. Auto-derived from ``name``
   *  when blank; admin can override for a cleaner URL. */
  share_slug: string | null;
  /** When true (default), visitor messages are persisted and prior
   *  history is loaded into the LLM context. When false the agent is
   *  ephemeral — sessions are still created (visitor counts work) but
   *  no message rows are written and each LLM turn sees only the
   *  current user message. */
  history_enabled: boolean;
  llm_source_ids: string[];
  mcp_server_ids: string[];
  /**
   * Per-link enabled map for the MCP attach. Computed at serialization
   * time on the server — the UI uses it to render per-server toggles
   * in the dialog (so admin can disable one server for this widget
   * without removing the link).
   */
  mcp_server_enabled: Record<string, boolean>;
  config: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
}

export interface WidgetAgentCreate {
  name: string;
  description?: string | null;
  system_prompt?: string | null;
  model?: string | null;
  knowledge_base_id?: string | null;
  enabled?: boolean;
  is_public?: boolean;
  share_slug?: string | null;
  history_enabled?: boolean;
  llm_source_ids?: string[];
  mcp_server_ids?: string[];
  /** Per-server toggle; missing keys default to true on insert. */
  mcp_server_enabled?: Record<string, boolean> | null;
  config?: Record<string, unknown> | null;
}

export interface WidgetAgentUpdate {
  name?: string | null;
  description?: string | null;
  system_prompt?: string | null;
  model?: string | null;
  knowledge_base_id?: string | null;
  enabled?: boolean | null;
  is_public?: boolean | null;
  /** Setting an empty string re-derives the slug from ``name``. */
  share_slug?: string | null;
  history_enabled?: boolean | null;
  llm_source_ids?: string[] | null;
  mcp_server_ids?: string[] | null;
  mcp_server_enabled?: Record<string, boolean> | null;
  config?: Record<string, unknown> | null;
}

// ----- Widget Tokens -----

/**
 * Token Out — `token` is the plaintext admin sees (per user request
 * "token 一直明文"). Visitors never see this schema; they present
 * the plaintext via the `X-Widget-Token` header.
 */
export interface WidgetToken {
  id: string;
  name: string;
  token: string;
  site_url: string | null;
  widget_agent_id: string;
  /** Denormalized for the table view — server joins it in. */
  widget_agent_name: string | null;
  enabled: boolean;
  created_at: string;
  updated_at: string;
  last_used_at: string | null;
  session_count: number;
}

export interface WidgetTokenCreate {
  name: string;
  site_url?: string | null;
  widget_agent_id: string;
  enabled?: boolean;
}

export interface WidgetTokenUpdate {
  name?: string | null;
  site_url?: string | null;
  widget_agent_id?: string | null;
  enabled?: boolean | null;
}

/** Response for the rotate endpoint — only the new plaintext. */
export interface WidgetTokenRotateResult {
  token: string;
}

// ----- Rate Limit Config (P0-1) -----

/**
 * Singleton row from `GET /api/v1/admin/rate-limit-config`. Four per-hour
 * caps plus a master kill switch. `source` is "db" when the operator
 * has edited the row at least once, "env" otherwise (signals whether
 * the displayed values are the seeded defaults or admin overrides).
 */
export interface RateLimitConfig {
  enabled: boolean;
  per_user_per_hour: number;
  per_visitor_per_hour: number;
  per_widget_token_per_hour: number;
  per_ip_per_hour: number;
  updated_at: string;
  updated_by: string | null;
  source: "db" | "env";
}

/**
 * Partial-update payload — every field optional. The service layer
 * PATCHes only the ones the operator sent. Server enforces `>= 1` on
 * the four numeric caps.
 */
export interface RateLimitConfigUpdate {
  enabled?: boolean | null;
  per_user_per_hour?: number | null;
  per_visitor_per_hour?: number | null;
  per_widget_token_per_hour?: number | null;
  per_ip_per_hour?: number | null;
}

// ----- Chat Log (P0-2) -----

/** Three backend sources the chat log surfaces. The union is
 *  exported separately so client code can reuse it in
 *  `Record<ChatLogSource, …>` maps and routing helpers. */
export type ChatLogSource = "login" | "public_share" | "widget_embed";

/**
 * One row in `/api/v1/admin/chat-log/conversations`. Identity is the
 * `(source, id)` tuple — ids are only unique within a source.
 */
export interface ChatLogConversation {
  id: string;
  source: ChatLogSource;
  title: string;
  /** Free-form label so the UI can render it uniformly per source:
   *  - login        → "Alice <alice@example.com>"
   *  - public_share → "访客 aabbccdd · 客服小助手 (my-slug)"
   *  - widget_embed → "访客 aabbccdd · Token Name" */
  actor_label: string;
  agent_name: string | null;
  /** Last message preview, truncated to ~80 chars + ellipsis. */
  last_message_preview: string | null;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ChatLogListResponse {
  items: ChatLogConversation[];
  total: number;
  limit: number;
  offset: number;
}

/** Filters for the chat-log list. Mirrors the backend
 * ``ChatLogListFilters`` query params — every field optional. */
export interface ChatLogListFilters {
  source?: ChatLogSource | null;
  /** Session-level keyword — title or first user message. */
  q?: string | null;
  /** login only. */
  user_email?: string | null;
  /** widget_embed only (exact UUID). */
  widget_token_id?: string | null;
  /** public_share + widget_embed. */
  visitor_id?: string | null;
  /** Substring on agent template / widget agent name. */
  agent_name?: string | null;
  from_dt?: string | null;
  to_dt?: string | null;
  limit?: number;
  offset?: number;
}

/** Detail view — message thread uses the chat-page's MessageOut shape
 * so MessageBubble renders it without translation. */
export interface ChatLogDetail extends Omit<ChatLogConversation, "last_message_preview" | "message_count"> {
  messages: Array<{
    id: string;
    conversation_id: string;
    role: "user" | "assistant" | "system" | "tool";
    content: string;
    tool_calls: Array<{ id: string; name: string; args: Record<string, unknown> }> | null;
    tool_call_id: string | null;
    tokens_in: number | null;
    tokens_out: number | null;
    created_at: string;
  }>;
}