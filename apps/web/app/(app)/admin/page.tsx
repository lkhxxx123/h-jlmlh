"use client";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams, usePathname } from "next/navigation";
import { useRequireAuth } from "@/lib/auth/hooks";
import { adminApi } from "@/lib/api/admin";
import { AgentConfigCard } from "./_components/AgentConfigCard";
import { AgentTemplateDialog, type AgentTemplateFormData } from "./_components/AgentTemplateDialog";
import { McpServerTable } from "./_components/McpServerTable";
import { McpServerDialog } from "./_components/McpServerDialog";
import { KnowledgeBaseTable } from "./_components/KnowledgeBaseTable";
import { KnowledgeBaseDialog } from "./_components/KnowledgeBaseDialog";
import { LlmSourceTable } from "./_components/LlmSourceTable";
import { LlmSourceDialog } from "./_components/LlmSourceDialog";
import { WidgetAgentSection } from "./_components/WidgetAgentSection";
import { WidgetAgentDialog, type WidgetAgentFormData } from "./_components/WidgetAgentDialog";
import { WidgetTokenSection } from "./_components/WidgetTokenSection";
import { WidgetTokenDialog } from "./_components/WidgetTokenDialog";
import { RateLimitSettings } from "./_components/RateLimitSettings";
import {
  AdminSidebar, AdminMobileTabs, type AdminTab, type WidgetSubTab,
} from "./_components/AdminSidebar";
import type {
  AgentTemplate, LlmSource, McpServer, KnowledgeBase,
  LlmSourceCreate, RateLimitConfigUpdate, WidgetAgent, WidgetAgentUpdate, WidgetToken,
} from "@/lib/types/admin";
import { ShieldAlert } from "lucide-react";
import Link from "next/link";
import { Button } from "@/components/ui/button";

type DialogState =
  | { kind: "none" }
  | { kind: "template"; mode: "create" | "edit"; initial: AgentTemplate | null }
  | { kind: "mcp"; mode: "create" | "edit"; initial: McpServer | null }
  | { kind: "kb"; mode: "create" | "edit"; initial: KnowledgeBase | null }
  | { kind: "llm"; mode: "create" | "edit"; initial: LlmSource | null }
  | { kind: "widget_agent"; mode: "create" | "edit"; initial: WidgetAgent | null }
  | { kind: "widget_token"; mode: "create" | "edit"; initial: WidgetToken | null };

// Absolute base URL for the embed snippet (widget.js + API). Falls back to
// the same env as the in-app client, but that default is a relative path
// and only useful for self-hosted embed where /widget.js is reverse-proxied.
const EMBED_API_BASE =
  process.env.NEXT_PUBLIC_EMBED_API_BASE ||
  process.env.NEXT_PUBLIC_API_BASE ||
  "/api/v1";

const VALID_TABS: readonly AdminTab[] = ["agent", "llm", "mcp", "kb", "widget", "rate-limit"];
const VALID_SUB: readonly WidgetSubTab[] = ["agent", "token"];

export default function AdminPage() {
  const { user, loading } = useRequireAuth();
  const qc = useQueryClient();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();

  // Tab state — driven from ?tab= so deep links / refresh preserve position.
  // Falls back to a known-good value when the URL has garbage.
  const tabFromUrl = ((): AdminTab => {
    const raw = searchParams.get("tab");
    return (VALID_TABS as readonly string[]).includes(raw ?? "") ? (raw as AdminTab) : "agent";
  })();
  const widgetSubFromUrl = ((): WidgetSubTab => {
    const raw = searchParams.get("sub");
    return (VALID_SUB as readonly string[]).includes(raw ?? "") ? (raw as WidgetSubTab) : "agent";
  })();
  const [tab, setTabState] = useState<AdminTab>(tabFromUrl);
  const [widgetSub, setWidgetSubState] = useState<WidgetSubTab>(widgetSubFromUrl);

  function writeUrl(nextTab: AdminTab, nextSub: WidgetSubTab) {
    const params = new URLSearchParams();
    params.set("tab", nextTab);
    if (nextTab === "widget") params.set("widget", nextSub);
    // scroll: false so the content panel keeps its position when switching
    // tabs (Next's default would scroll the new top of page into view).
    router.replace(`${pathname}?${params.toString()}`, { scroll: false });
  }

  function setTab(t: AdminTab) {
    setTabState(t);
    writeUrl(t, widgetSub);
  }
  function setWidgetSub(s: WidgetSubTab) {
    setWidgetSubState(s);
    writeUrl(tab, s);
  }

  // ---- queries ----
  const activeTpl = useQuery({
    queryKey: ["admin", "active-template"],
    queryFn: () => adminApi.getActiveTemplate(),
    retry: false,
  });
  const mcps = useQuery({
    queryKey: ["admin", "mcp-servers"],
    queryFn: () => adminApi.listMcpServers(),
  });
  const kbs = useQuery({
    queryKey: ["admin", "knowledge-bases"],
    queryFn: () => adminApi.listKnowledgeBases(),
  });
  const llms = useQuery({
    queryKey: ["admin", "llm-sources"],
    queryFn: () => adminApi.listLlmSources(),
  });
  const widgetAgents = useQuery({
    queryKey: ["admin", "widget-agents"],
    queryFn: () => adminApi.listWidgetAgents(),
  });
  const widgetTokens = useQuery({
    queryKey: ["admin", "widget-tokens"],
    queryFn: () => adminApi.listWidgetTokens(),
  });
  const rateLimit = useQuery({
    queryKey: ["admin", "rate-limit-config"],
    queryFn: () => adminApi.getRateLimitConfig(),
    // Always refetch on tab focus — the meta footer ("上次更新") needs
    // to reflect edits other admins just made.
    refetchOnWindowFocus: true,
  });

  // ---- mutations ----
  const updateTpl = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Parameters<typeof adminApi.updateTemplate>[1] }) =>
      adminApi.updateTemplate(id, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin"] }),
  });
  const createMcp = useMutation({
    mutationFn: (body: Parameters<typeof adminApi.createMcpServer>[0]) =>
      adminApi.createMcpServer(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "mcp-servers"] }),
  });
  const updateMcp = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Parameters<typeof adminApi.updateMcpServer>[1] }) =>
      adminApi.updateMcpServer(id, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "mcp-servers"] }),
  });
  const deleteMcp = useMutation({
    mutationFn: (id: string) => adminApi.deleteMcpServer(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "mcp-servers"] }),
  });
  const createKb = useMutation({
    mutationFn: (body: Parameters<typeof adminApi.createKnowledgeBase>[0]) =>
      adminApi.createKnowledgeBase(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "knowledge-bases"] }),
  });
  const updateKb = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Parameters<typeof adminApi.updateKnowledgeBase>[1] }) =>
      adminApi.updateKnowledgeBase(id, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "knowledge-bases"] }),
  });
  const deleteKb = useMutation({
    mutationFn: (id: string) => adminApi.deleteKnowledgeBase(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "knowledge-bases"] }),
  });
  const createLlm = useMutation({
    mutationFn: (body: LlmSourceCreate) => adminApi.createLlmSource(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "llm-sources"] }),
  });
  const updateLlm = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Parameters<typeof adminApi.updateLlmSource>[1] }) =>
      adminApi.updateLlmSource(id, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "llm-sources"] }),
  });
  const deleteLlm = useMutation({
    mutationFn: (id: string) => adminApi.deleteLlmSource(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "llm-sources"] }),
  });
  const createWidgetAgent = useMutation({
    mutationFn: (body: WidgetAgentFormData) => adminApi.createWidgetAgent(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "widget-agents"] }),
  });
  const updateWidgetAgent = useMutation({
    mutationFn: ({ id, body }: { id: string; body: WidgetAgentUpdate }) =>
      adminApi.updateWidgetAgent(id, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "widget-agents"] }),
  });
  const deleteWidgetAgent = useMutation({
    mutationFn: (id: string) => adminApi.deleteWidgetAgent(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "widget-agents"] }),
  });
  const createWidgetToken = useMutation({
    mutationFn: (body: Parameters<typeof adminApi.createWidgetToken>[0]) =>
      adminApi.createWidgetToken(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "widget-tokens"] }),
  });
  const updateWidgetToken = useMutation({
    mutationFn: ({ id, body }: {
      id: string;
      body: Parameters<typeof adminApi.updateWidgetToken>[1];
    }) => adminApi.updateWidgetToken(id, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "widget-tokens"] }),
  });
  const deleteWidgetToken = useMutation({
    mutationFn: (id: string) => adminApi.deleteWidgetToken(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "widget-tokens"] }),
  });
  const rotateWidgetToken = useMutation({
    mutationFn: (id: string) => adminApi.rotateWidgetToken(id),
  });
  const updateRateLimit = useMutation({
    mutationFn: (body: RateLimitConfigUpdate) =>
      adminApi.updateRateLimitConfig(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "rate-limit-config"] }),
  });

  const [dialog, setDialog] = useState<DialogState>({ kind: "none" });
  const [mcpTogglePending, setMcpTogglePending] = useState<string | null>(null);

  if (loading) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground">
        加载中…
      </div>
    );
  }
  if (!user || !user.is_admin) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 text-center">
        <ShieldAlert className="h-8 w-8 text-muted-foreground/50" />
        <p className="text-sm text-muted-foreground">没有访问权限（需要 admin）</p>
        <Button asChild variant="outline" size="sm">
          <Link href="/">返回对话</Link>
        </Button>
      </div>
    );
  }

  const template = activeTpl.data;
  const serverList = mcps.data ?? [];
  const kbList = kbs.data ?? [];
  const llmList = llms.data ?? [];
  const widgetAgentList = widgetAgents.data ?? [];
  const widgetTokenList = widgetTokens.data ?? [];
  const rateLimitConfig = rateLimit.data;

  return (
    <div className="flex h-full">
      <AdminSidebar
        activeTab={tab}
        activeWidgetSub={widgetSub}
        onTabChange={setTab}
        onWidgetSubChange={setWidgetSub}
        pathname={pathname}
      />

      <main className="flex-1 min-w-0 flex flex-col">
        <AdminMobileTabs
          activeTab={tab}
          activeWidgetSub={widgetSub}
          onTabChange={setTab}
          onWidgetSubChange={setWidgetSub}
          pathname={pathname}
        />

        <div className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-3xl space-y-6 p-6 pb-16">
            {tab === "agent" && (
              <section>
                {activeTpl.isLoading ? (
                  <div className="rounded-lg border border-border/60 p-8 text-center text-sm text-muted-foreground">
                    加载中…
                  </div>
                ) : activeTpl.error || !template ? (
                  <div className="rounded-lg border border-dashed border-border/60 p-8 text-center">
                    <p className="text-sm text-muted-foreground">还没有启用的 agent 模板</p>
                    <p className="mt-1 text-xs text-muted-foreground">
                      通过 SQL 插入一行或用下面"新建"功能
                    </p>
                    <Button
                      size="sm"
                      className="mt-3"
                      onClick={() => setDialog({ kind: "template", mode: "create", initial: null })}
                    >
                      新建模板
                    </Button>
                  </div>
                ) : (
                  <AgentConfigCard
                    template={template}
                    onEdit={() => setDialog({ kind: "template", mode: "edit", initial: template })}
                    allLlms={llmList}
                    allMcps={serverList}
                    allKbs={kbList}
                  />
                )}
              </section>
            )}

            {tab === "llm" && (
              <LlmSourceTable
                sources={llmList}
                onCreate={() => setDialog({ kind: "llm", mode: "create", initial: null })}
                onEdit={(s) => setDialog({ kind: "llm", mode: "edit", initial: s })}
                onDelete={(s) => {
                  if (confirm(`删除 LLM 源 "${s.name}"？进行中的聊天请求会失败。`)) {
                    deleteLlm.mutate(s.id);
                  }
                }}
                onTest={async (s) => adminApi.testLlmSource(s.id)}
                onResetHealth={async (s) => {
                  if (confirm(`重置 "${s.name}" 的健康统计？会清空成功/失败计数和熔断状态。`)) {
                    await updateLlm.mutateAsync({ id: s.id, body: { reset_health: true } });
                  }
                }}
              />
            )}

            {tab === "mcp" && (
              <McpServerTable
                servers={serverList}
                onCreate={() => setDialog({ kind: "mcp", mode: "create", initial: null })}
                onEdit={(s) => setDialog({ kind: "mcp", mode: "edit", initial: s })}
                onToggleEnabled={(s) => {
                  setMcpTogglePending(s.id);
                  updateMcp.mutate(
                    { id: s.id, body: { enabled: !s.enabled } },
                    {
                      onSettled: () => setMcpTogglePending(null),
                    },
                  );
                }}
                onDelete={(s) => {
                  if (confirm(`删除 MCP "${s.name}"? 关联的模板会停止使用它。`)) {
                    deleteMcp.mutate(s.id);
                  }
                }}
                pendingId={mcpTogglePending}
              />
            )}

            {tab === "kb" && (
              <KnowledgeBaseTable
                knowledgeBases={kbList}
                onCreate={() => setDialog({ kind: "kb", mode: "create", initial: null })}
                onEdit={(kb) => setDialog({ kind: "kb", mode: "edit", initial: kb })}
                onDelete={(kb) => {
                  if (confirm(`删除知识库 "${kb.name}"?`)) {
                    deleteKb.mutate(kb.id);
                  }
                }}
              />
            )}

            {tab === "widget" && widgetSub === "agent" && (
              <WidgetAgentSection
                agents={widgetAgentList}
                onCreate={() => setDialog({ kind: "widget_agent", mode: "create", initial: null })}
                onEdit={(a) => setDialog({ kind: "widget_agent", mode: "edit", initial: a })}
                onDelete={(a) => {
                  if (confirm(`删除 Widget Agent "${a.name}"? 关联的 token 会失败。`)) {
                    deleteWidgetAgent.mutate(a.id);
                  }
                }}
                onToggleEnabled={(a) => updateWidgetAgent.mutate({ id: a.id, body: { enabled: !a.enabled } })}
              />
            )}

            {tab === "widget" && widgetSub === "token" && (
              <WidgetTokenSection
                tokens={widgetTokenList}
                onCreate={() => setDialog({ kind: "widget_token", mode: "create", initial: null })}
                onEdit={(t) => setDialog({ kind: "widget_token", mode: "edit", initial: t })}
                onDelete={(t) => {
                  if (confirm(`删除 Widget Token "${t.name}"? 历史访客会话也会一起被清。`)) {
                    deleteWidgetToken.mutate(t.id);
                  }
                }}
                onToggleEnabled={(t) => updateWidgetToken.mutate({ id: t.id, body: { enabled: !t.enabled } })}
                apiBase={EMBED_API_BASE}
              />
            )}

            {tab === "rate-limit" && (
              <section>
                {rateLimit.isLoading ? (
                  <div className="rounded-lg border border-border/60 p-8 text-center text-sm text-muted-foreground">
                    加载中…
                  </div>
                ) : rateLimit.error || !rateLimitConfig ? (
                  <div className="rounded-lg border border-dashed border-border/60 p-8 text-center text-sm text-muted-foreground">
                    加载限流配置失败
                  </div>
                ) : (
                  <RateLimitSettings
                    config={rateLimitConfig}
                    onSave={async (body) => {
                      await updateRateLimit.mutateAsync(body);
                    }}
                    currentUserId={user!.id}
                  />
                )}
              </section>
            )}
          </div>
        </div>
      </main>

      {/* Dialogs — global, mounted at the page root so opening a row
          while another tab is active still works (e.g. admin opens
          the LLM dialog from the LLM tab, switches to MCP, comes
          back, dialog is still there). */}
      {dialog.kind === "template" && template && (
        <AgentTemplateDialog
          key={`edit-${template.id}`}
          initial={dialog.initial}
          open
          onOpenChange={(o) => !o && setDialog({ kind: "none" })}
          availableLlms={llmList}
          availableMcps={serverList}
          availableKbs={kbList}
          onSubmit={async (data) => {
            await updateTpl.mutateAsync({ id: template.id, body: data });
          }}
        />
      )}
      {dialog.kind === "template" && !template && dialog.mode === "create" && (
        <AgentTemplateDialog
          key="create-template"
          initial={null}
          open
          onOpenChange={(o) => !o && setDialog({ kind: "none" })}
          availableLlms={llmList}
          availableMcps={serverList}
          availableKbs={kbList}
          onSubmit={async (data) => {
            await adminApi.createTemplate(data);
            qc.invalidateQueries({ queryKey: ["admin"] });
          }}
        />
      )}

      {dialog.kind === "mcp" && (
        <McpServerDialog
          key={`mcp-${dialog.mode}-${dialog.initial?.id ?? "new"}`}
          mode={dialog.mode}
          initial={dialog.initial}
          open
          onOpenChange={(o) => !o && setDialog({ kind: "none" })}
          onSubmit={async (data) => {
            if (dialog.mode === "create") {
              await createMcp.mutateAsync(data);
            } else if (dialog.initial) {
              await updateMcp.mutateAsync({ id: dialog.initial.id, body: data });
            }
          }}
        />
      )}

      {dialog.kind === "kb" && (
        <KnowledgeBaseDialog
          key={`kb-${dialog.mode}-${dialog.initial?.id ?? "new"}`}
          mode={dialog.mode}
          initial={dialog.initial}
          open
          onOpenChange={(o) => !o && setDialog({ kind: "none" })}
          onSubmit={async (data) => {
            if (dialog.mode === "create") {
              await createKb.mutateAsync(data);
            } else if (dialog.initial) {
              await updateKb.mutateAsync({ id: dialog.initial.id, body: data });
            }
          }}
          onTest={async (body) => {
            if (dialog.mode === "create") {
              return adminApi.testKnowledgeBaseConfig(body);
            }
            if (dialog.initial) {
              return adminApi.testKnowledgeBase(dialog.initial.id);
            }
            throw new Error("no KB selected");
          }}
        />
      )}

      {dialog.kind === "llm" && (
        <LlmSourceDialog
          key={`llm-${dialog.mode}-${dialog.initial?.id ?? "new"}`}
          mode={dialog.mode}
          initial={dialog.initial}
          open
          onOpenChange={(o) => !o && setDialog({ kind: "none" })}
          onSubmit={async (data) => {
            if (dialog.mode === "create") {
              await createLlm.mutateAsync(data);
            } else if (dialog.initial) {
              await updateLlm.mutateAsync({ id: dialog.initial.id, body: data });
            }
          }}
          onTest={async (body) => {
            if (dialog.mode === "create") {
              return adminApi.testLlmConfig(body);
            }
            if (dialog.initial) {
              return adminApi.testLlmSource(dialog.initial.id);
            }
            throw new Error("no source selected");
          }}
        />
      )}

      {dialog.kind === "widget_agent" && (
        <WidgetAgentDialog
          key={`wa-${dialog.mode}-${dialog.initial?.id ?? "new"}`}
          initial={dialog.initial}
          open
          onOpenChange={(o) => !o && setDialog({ kind: "none" })}
          availableLlms={llmList}
          availableMcps={serverList}
          availableKbs={kbList}
          onSubmit={async (data) => {
            if (dialog.mode === "create") {
              await createWidgetAgent.mutateAsync(data);
            } else if (dialog.initial) {
              await updateWidgetAgent.mutateAsync({ id: dialog.initial.id, body: data });
            }
          }}
        />
      )}

      {dialog.kind === "widget_token" && (
        <WidgetTokenDialog
          key={`wt-${dialog.mode}-${dialog.initial?.id ?? "new"}`}
          mode={dialog.mode}
          initial={dialog.initial}
          open
          onOpenChange={(o) => !o && setDialog({ kind: "none" })}
          availableAgents={widgetAgentList}
          onSubmit={async (data) => {
            if (dialog.mode === "create") {
              await createWidgetToken.mutateAsync(data);
            } else if (dialog.initial) {
              await updateWidgetToken.mutateAsync({ id: dialog.initial.id, body: data });
            }
          }}
          onRotate={dialog.mode === "edit" ? rotateWidgetToken.mutateAsync : undefined}
        />
      )}
    </div>
  );
}