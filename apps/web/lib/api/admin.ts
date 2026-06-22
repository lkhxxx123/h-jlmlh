import { apiFetch } from "./client";
import type {
  AgentTemplate, AgentTemplateCreate, AgentTemplateUpdate,
  ChatLogDetail, ChatLogListFilters, ChatLogListResponse,
  KnowledgeBase, KnowledgeBaseCreate, KnowledgeBaseTestResult, KnowledgeBaseUpdate,
  LlmSource, LlmSourceCreate, LlmSourceTestResult, LlmSourceUpdate,
  McpServer, McpServerCreate, McpServerTestResult, McpServerUpdate,
  RateLimitConfig, RateLimitConfigUpdate,
  WidgetAgent, WidgetAgentCreate, WidgetAgentUpdate,
  WidgetToken, WidgetTokenCreate, WidgetTokenRotateResult, WidgetTokenUpdate,
} from "@/lib/types/admin";

// Active agent template (the single one the admin UI binds to).
// 404 if no enabled template exists.
async function getActiveTemplate(): Promise<AgentTemplate> {
  return apiFetch<AgentTemplate>("/admin/active-template");
}

export const adminApi = {
  // Active template
  getActiveTemplate,

  // MCP servers
  listMcpServers: () => apiFetch<McpServer[]>("/admin/mcp-servers"),
  getMcpServer: (id: string) =>
    apiFetch<McpServer>(`/admin/mcp-servers/${id}`),
  createMcpServer: (body: McpServerCreate) =>
    apiFetch<McpServer>("/admin/mcp-servers", { method: "POST", body: JSON.stringify(body) }),
  updateMcpServer: (id: string, body: McpServerUpdate) =>
    apiFetch<McpServer>(`/admin/mcp-servers/${id}`, {
      method: "PATCH", body: JSON.stringify(body),
    }),
  deleteMcpServer: (id: string) =>
    apiFetch<void>(`/admin/mcp-servers/${id}`, { method: "DELETE" }),
  // Probe a config inline (create dialog "测试连接" button).
  testMcpConfig: (body: McpServerCreate) =>
    apiFetch<McpServerTestResult>("/admin/mcp-servers/test-config", {
      method: "POST", body: JSON.stringify(body),
    }),
  // Probe a saved server row (edit dialog "测试连接" button).
  testMcpServer: (id: string) =>
    apiFetch<McpServerTestResult>(`/admin/mcp-servers/${id}/test`, {
      method: "POST",
    }),

  // Knowledge bases
  listKnowledgeBases: () => apiFetch<KnowledgeBase[]>("/admin/knowledge-bases"),
  getKnowledgeBase: (id: string) =>
    apiFetch<KnowledgeBase>(`/admin/knowledge-bases/${id}`),
  createKnowledgeBase: (body: KnowledgeBaseCreate) =>
    apiFetch<KnowledgeBase>("/admin/knowledge-bases", { method: "POST", body: JSON.stringify(body) }),
  updateKnowledgeBase: (id: string, body: KnowledgeBaseUpdate) =>
    apiFetch<KnowledgeBase>(`/admin/knowledge-bases/${id}`, {
      method: "PATCH", body: JSON.stringify(body),
    }),
  deleteKnowledgeBase: (id: string) =>
    apiFetch<void>(`/admin/knowledge-bases/${id}`, { method: "DELETE" }),
  // Probe a candidate KB WITHOUT saving (create dialog test button).
  testKnowledgeBaseConfig: (body: KnowledgeBaseCreate) =>
    apiFetch<KnowledgeBaseTestResult>("/admin/knowledge-bases/test-config", {
      method: "POST", body: JSON.stringify(body),
    }),
  // Probe a saved KB row (edit dialog test button).
  testKnowledgeBase: (id: string) =>
    apiFetch<KnowledgeBaseTestResult>(`/admin/knowledge-bases/${id}/test`, {
      method: "POST",
    }),

  // Agent templates (the active one is what we edit; full list kept for
  // future multi-template UI).
  listTemplates: () => apiFetch<AgentTemplate[]>("/admin/agent-templates"),
  getTemplate: (id: string) =>
    apiFetch<AgentTemplate>(`/admin/agent-templates/${id}`),
  createTemplate: (body: AgentTemplateCreate) =>
    apiFetch<AgentTemplate>("/admin/agent-templates", { method: "POST", body: JSON.stringify(body) }),
  updateTemplate: (id: string, body: AgentTemplateUpdate) =>
    apiFetch<AgentTemplate>(`/admin/agent-templates/${id}`, {
      method: "PATCH", body: JSON.stringify(body),
    }),
  deleteTemplate: (id: string) =>
    apiFetch<void>(`/admin/agent-templates/${id}`, { method: "DELETE" }),

  // LLM sources — admin-managed upstream credentials with weighted load
  // balancing + runtime retry / circuit breaker.
  listLlmSources: () => apiFetch<LlmSource[]>("/admin/llm-sources"),
  createLlmSource: (body: LlmSourceCreate) =>
    apiFetch<LlmSource>("/admin/llm-sources", { method: "POST", body: JSON.stringify(body) }),
  updateLlmSource: (id: string, body: LlmSourceUpdate) =>
    apiFetch<LlmSource>(`/admin/llm-sources/${id}`, {
      method: "PATCH", body: JSON.stringify(body),
    }),
  deleteLlmSource: (id: string) =>
    apiFetch<void>(`/admin/llm-sources/${id}`, { method: "DELETE" }),
  // Probe a candidate source WITHOUT saving (create dialog test button).
  testLlmConfig: (body: LlmSourceCreate) =>
    apiFetch<LlmSourceTestResult>("/admin/llm-sources/test-config", {
      method: "POST", body: JSON.stringify(body),
    }),
  // Probe a saved source row (edit dialog test button).
  testLlmSource: (id: string) =>
    apiFetch<LlmSourceTestResult>(`/admin/llm-sources/${id}/test`, {
      method: "POST",
    }),

  // Widget agents — independent agent config for the embeddable widget.
  listWidgetAgents: () => apiFetch<WidgetAgent[]>("/admin/widget-agents"),
  createWidgetAgent: (body: WidgetAgentCreate) =>
    apiFetch<WidgetAgent>("/admin/widget-agents", { method: "POST", body: JSON.stringify(body) }),
  updateWidgetAgent: (id: string, body: WidgetAgentUpdate) =>
    apiFetch<WidgetAgent>(`/admin/widget-agents/${id}`, {
      method: "PATCH", body: JSON.stringify(body),
    }),
  deleteWidgetAgent: (id: string) =>
    apiFetch<void>(`/admin/widget-agents/${id}`, { method: "DELETE" }),

  // Widget tokens — site-level API keys. Plaintext is always returned
  // on the wire (admin copies it into the embed snippet).
  listWidgetTokens: () => apiFetch<WidgetToken[]>("/admin/widget-tokens"),
  createWidgetToken: (body: WidgetTokenCreate) =>
    apiFetch<WidgetToken>("/admin/widget-tokens", { method: "POST", body: JSON.stringify(body) }),
  updateWidgetToken: (id: string, body: WidgetTokenUpdate) =>
    apiFetch<WidgetToken>(`/admin/widget-tokens/${id}`, {
      method: "PATCH", body: JSON.stringify(body),
    }),
  deleteWidgetToken: (id: string) =>
    apiFetch<void>(`/admin/widget-tokens/${id}`, { method: "DELETE" }),
  rotateWidgetToken: (id: string) =>
    apiFetch<WidgetTokenRotateResult>(`/admin/widget-tokens/${id}/rotate`, {
      method: "POST",
    }),

  // Rate-limit config (P0-1). Singleton row. PUT supports partial
  // updates — the service PATCHes only the fields you send.
  getRateLimitConfig: () =>
    apiFetch<RateLimitConfig>("/admin/rate-limit-config"),
  updateRateLimitConfig: (body: RateLimitConfigUpdate) =>
    apiFetch<RateLimitConfig>("/admin/rate-limit-config", {
      method: "PUT", body: JSON.stringify(body),
    }),

  // Chat log (P0-2). Per-user conversation audit log across the
  // 3 backend sources (login / public_share / widget_embed). The
  // detail endpoint takes (source, id) so a UUID from one table
  // can't silently resolve in another.
  listChatLog: (filters: ChatLogListFilters = {}) => {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(filters)) {
      if (v === null || v === undefined || v === "") continue;
      qs.set(k, String(v));
    }
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch<ChatLogListResponse>(`/admin/chat-log/conversations${suffix}`);
  },
  getChatLogConversation: (
    source: "login" | "public_share" | "widget_embed",
    id: string,
  ) =>
    apiFetch<ChatLogDetail>(
      `/admin/chat-log/conversations/${source}/${id}`,
    ),
};