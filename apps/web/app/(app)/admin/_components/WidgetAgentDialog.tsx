"use client";
import { useState, useEffect } from "react";
import { Sparkles, Wrench, BookOpen, Cpu } from "lucide-react";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";
import type {
  KnowledgeBase, LlmSource, McpServer, WidgetAgent,
} from "@/lib/types/admin";

export interface WidgetAgentFormData {
  name: string;
  description: string | null;
  system_prompt: string | null;
  model: string | null;
  knowledge_base_id: string | null;
  enabled: boolean;
  is_public: boolean;
  share_slug: string | null;
  history_enabled: boolean;
  llm_source_ids: string[];
  mcp_server_ids: string[];
  mcp_server_enabled: Record<string, boolean>;
}

interface Props {
  initial: WidgetAgent | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSubmit: (data: WidgetAgentFormData) => Promise<void>;
  availableLlms: LlmSource[];
  availableMcps: McpServer[];
  availableKbs: KnowledgeBase[];
}

export function WidgetAgentDialog({
  initial, open, onOpenChange, onSubmit,
  availableLlms, availableMcps, availableKbs,
}: Props) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [systemPrompt, setSystemPrompt] = useState("");
  const [model, setModel] = useState("");
  const [kbId, setKbId] = useState<string>("");
  const [llmIds, setLlmIds] = useState<Set<string>>(new Set());
  // Set of "attached" MCP server ids.
  const [mcpIds, setMcpIds] = useState<Set<string>>(new Set());
  // Per-link enabled map; only entries that are attached AND have an
  // explicit false are honored. Untouched = default enabled.
  const [mcpEnabled, setMcpEnabled] = useState<Record<string, boolean>>({});
  const [enabled, setEnabled] = useState(true);
  const [isPublic, setIsPublic] = useState(false);
  const [historyEnabled, setHistoryEnabled] = useState(true);
  // ``slugDirty`` distinguishes "admin explicitly cleared the field"
  // (send an empty string → server re-derives from name) from "admin
  // never touched the field" (omit it → keep the current slug). The
  // service uses ``model_fields_set`` to tell them apart.
  const [slugDirty, setSlugDirty] = useState(false);
  const [shareSlug, setShareSlug] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    if (initial) {
      setName(initial.name);
      setDescription(initial.description ?? "");
      setSystemPrompt(initial.system_prompt ?? "");
      setModel(initial.model ?? "");
      setKbId(initial.knowledge_base_id ?? "");
      setLlmIds(new Set(initial.llm_source_ids ?? []));
      setMcpIds(new Set(initial.mcp_server_ids ?? []));
      setMcpEnabled({ ...(initial.mcp_server_enabled ?? {}) });
      setEnabled(initial.enabled);
      setIsPublic(initial.is_public ?? false);
      setHistoryEnabled(initial.history_enabled ?? true);
      setShareSlug(initial.share_slug ?? "");
      setSlugDirty(false);
    } else {
      setName(""); setDescription(""); setSystemPrompt(""); setModel("");
      setKbId(""); setLlmIds(new Set()); setMcpIds(new Set()); setMcpEnabled({});
      setEnabled(true); setIsPublic(false); setHistoryEnabled(true);
      setShareSlug(""); setSlugDirty(false);
    }
    setError(null);
  }, [open, initial]);

  function toggleLlm(id: string) {
    setLlmIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleMcp(id: string) {
    setMcpIds((prev) => {
      const next = new Set(prev);
      const wasIn = next.has(id);
      if (wasIn) {
        next.delete(id);
        // Drop the enabled entry so the map doesn't carry stale state
        // for servers that are no longer attached.
        setMcpEnabled((em) => {
          const { [id]: _, ...rest } = em;
          return rest;
        });
      } else {
        next.add(id);
      }
      return next;
    });
  }

  function setMcpServerEnabled(id: string, val: boolean) {
    setMcpEnabled((prev) => ({ ...prev, [id]: val }));
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (!name.trim()) {
      setError("名称必填");
      return;
    }
    try {
      setSubmitting(true);
      await onSubmit({
        name: name.trim(),
        description: description.trim() || null,
        system_prompt: systemPrompt.trim() || null,
        model: model.trim() || null,
        knowledge_base_id: kbId || null,
        enabled,
        is_public: isPublic,
        history_enabled: historyEnabled,
        // Send null when untouched (server keeps current), or the typed
        // value (including empty string to re-derive).
        share_slug: slugDirty ? shareSlug.trim() || "" : null,
        llm_source_ids: Array.from(llmIds),
        mcp_server_ids: Array.from(mcpIds),
        // Only carry explicit-false entries; servers with no entry default
        // to true on the server side anyway. Sending every attached
        // server here would be redundant but harmless — we send the
        // map as-is so the UI's "off" toggles survive round-trip.
        mcp_server_enabled: mcpEnabled,
      });
      onOpenChange(false);
    } catch (e) {
      setError((e as Error).message || "提交失败");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Sparkles className="h-4 w-4" />
            {initial ? `编辑 ${initial.name}` : "新建 Widget Agent"}
          </DialogTitle>
          <DialogDescription>
            独立于主用户 agent 的访客对话配置。
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="grid grid-cols-[1fr_auto] gap-3 items-end">
            <div className="space-y-1.5">
              <Label htmlFor="wa-name">名称</Label>
              <Input id="wa-name" value={name} onChange={(e) => setName(e.target.value)} required />
            </div>
            <label className="flex items-center gap-2 text-sm pb-2">
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
                className="h-4 w-4 rounded border-border"
              />
              启用
            </label>
          </div>

          {/* Agent-level toggles that affect runtime behavior, not
              visibility. Kept in the main column (not the public-share
              dashed box) because they apply to the agent regardless of
              whether the share link is on. */}
          <label className="flex items-start gap-2 text-sm cursor-pointer">
            <input
              type="checkbox"
              checked={historyEnabled}
              onChange={(e) => setHistoryEnabled(e.target.checked)}
              className="h-4 w-4 mt-0.5 rounded border-border"
            />
            <div className="space-y-0.5">
              <div>保存对话记录</div>
              <p className="text-xs text-muted-foreground">
                关闭后 visitor 的消息不会被持久化，每次对话是独立的 LLM 轮次（不加载历史）。
                仍会创建 session 以便统计访客量。
              </p>
            </div>
          </label>

          <div className="space-y-1.5">
            <Label htmlFor="wa-desc">描述</Label>
            <Input id="wa-desc" value={description} onChange={(e) => setDescription(e.target.value)} />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="wa-prompt" className="flex items-center gap-2">
              <BookOpen className="h-3.5 w-3.5" /> System Prompt
            </Label>
            <textarea
              id="wa-prompt"
              value={systemPrompt}
              onChange={(e: React.ChangeEvent<HTMLTextAreaElement>) => setSystemPrompt(e.target.value)}
              placeholder="你是 widget 访客对话的助手..."
              rows={4}
              className="flex w-full rounded-md border border-input bg-background px-3 py-2 text-sm shadow-sm placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label htmlFor="wa-model">模型</Label>
              <Input
                id="wa-model"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder="（留空用 source 默认）"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="wa-kb">知识库</Label>
              <select
                id="wa-kb"
                value={kbId}
                onChange={(e) => setKbId(e.target.value)}
                className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
              >
                <option value="">（无）</option>
                {availableKbs.map((k) => (
                  <option key={k.id} value={k.id}>{k.name}</option>
                ))}
              </select>
            </div>
          </div>

          {availableLlms.length > 0 && (
            <div className="space-y-1.5">
              <Label className="flex items-center gap-2">
                <Cpu className="h-3.5 w-3.5" /> LLM 源
                <span className="text-xs text-muted-foreground">（空 = 全局池）</span>
              </Label>
              <div className="border rounded-md p-2 space-y-1 max-h-32 overflow-y-auto">
                {availableLlms.map((l) => (
                  <label key={l.id} className="flex items-center gap-2 text-sm cursor-pointer hover:bg-muted/30 px-1.5 py-0.5 rounded">
                    <input
                      type="checkbox"
                      checked={llmIds.has(l.id)}
                      onChange={() => toggleLlm(l.id)}
                      className="h-3.5 w-3.5"
                    />
                    <span>{l.name}</span>
                    <span className="text-xs text-muted-foreground">({l.provider}{l.default_model ? ` · ${l.default_model}` : ""})</span>
                  </label>
                ))}
              </div>
            </div>
          )}

          {availableMcps.length > 0 && (
            <div className="space-y-1.5">
              <Label className="flex items-center gap-2">
                <Wrench className="h-3.5 w-3.5" /> MCP 服务器
                <span className="text-xs text-muted-foreground">（可单独开关）</span>
              </Label>
              <div className="border rounded-md p-2 space-y-1 max-h-48 overflow-y-auto">
                {availableMcps.map((m) => {
                  const attached = mcpIds.has(m.id);
                  const enabled = attached ? (mcpEnabled[m.id] !== false) : false;
                  return (
                    <div key={m.id} className={cn(
                      "flex items-center gap-2 text-sm px-1.5 py-1 rounded",
                      attached ? "bg-muted/30" : "hover:bg-muted/10",
                    )}>
                      <input
                        type="checkbox"
                        checked={attached}
                        onChange={() => toggleMcp(m.id)}
                        className="h-3.5 w-3.5"
                      />
                      <span className={cn(attached ? "" : "text-muted-foreground")}>{m.name}</span>
                      <span className="text-xs text-muted-foreground">({m.transport})</span>
                      <label className={cn(
                        "ml-auto flex items-center gap-1 text-xs",
                        attached ? "" : "opacity-50 pointer-events-none",
                      )}>
                        <input
                          type="checkbox"
                          checked={enabled}
                          onChange={(e) => setMcpServerEnabled(m.id, e.target.checked)}
                          disabled={!attached}
                          className="h-3 w-3"
                        />
                        启用
                      </label>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Public-share section — at the bottom because it has the
              biggest blast radius (one checkbox opens the agent to the
              whole internet). */}
          <div className="rounded-md border border-dashed p-3 space-y-3 bg-muted/20">
            <label className="flex items-start gap-2 text-sm cursor-pointer">
              <input
                type="checkbox"
                checked={isPublic}
                onChange={(e) => setIsPublic(e.target.checked)}
                className="h-4 w-4 mt-0.5 rounded border-border"
              />
              <div className="space-y-0.5">
                <div>开启公开对话链接</div>
                <p className="text-xs text-muted-foreground">
                  任何人拿到 <code className="px-1 py-0.5 bg-background rounded">/share/{shareSlug || "(自动)"}</code> 都能跟这个 agent 对话,无需登录。
                </p>
              </div>
            </label>
            {isPublic && (
              <div className="space-y-1.5">
                <Label htmlFor="wa-slug">链接 slug（可选）</Label>
                <Input
                  id="wa-slug"
                  value={shareSlug}
                  onChange={(e) => { setSlugDirty(true); setShareSlug(e.target.value); }}
                  placeholder="留空自动从名称生成"
                />
                <p className="text-xs text-muted-foreground">
                  清空 + 保存 → 服务端自动从名称派生 slug。
                </p>
              </div>
            )}
          </div>

          {error && <p className="text-sm text-destructive">{error}</p>}

          <DialogFooter className="gap-2">
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>取消</Button>
            <Button type="submit" disabled={submitting}>
              {submitting ? "保存中…" : "保存"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}