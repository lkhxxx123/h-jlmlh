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
  AgentTemplate, KnowledgeBase, LlmSource, McpServer,
} from "@/lib/types/admin";

export interface AgentTemplateFormData {
  name: string;
  description: string | null;
  system_prompt: string | null;
  knowledge_base_id: string | null;
  enabled: boolean;
  llm_source_ids: string[];
  mcp_server_ids: string[];
}

interface Props {
  initial: AgentTemplate | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSubmit: (data: AgentTemplateFormData) => Promise<void>;
  // For the LLM / MCP multi-select + KB select inside the dialog
  availableLlms: LlmSource[];
  availableMcps: McpServer[];
  availableKbs: KnowledgeBase[];
}

export function AgentTemplateDialog({
  initial, open, onOpenChange, onSubmit,
  availableLlms, availableMcps, availableKbs,
}: Props) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [systemPrompt, setSystemPrompt] = useState("");
  const [kbId, setKbId] = useState<string>("");  // "" = no KB
  const [llmIds, setLlmIds] = useState<Set<string>>(new Set());
  const [mcpIds, setMcpIds] = useState<Set<string>>(new Set());
  const [enabled, setEnabled] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    if (initial) {
      setName(initial.name);
      setDescription(initial.description ?? "");
      setSystemPrompt(initial.system_prompt ?? "");
      setKbId(initial.knowledge_base_id ?? "");
      setLlmIds(new Set(initial.llm_source_ids ?? []));
      setMcpIds(new Set(initial.mcp_server_ids ?? []));
      setEnabled(initial.enabled);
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
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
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
        knowledge_base_id: kbId || null,
        enabled,
        llm_source_ids: Array.from(llmIds),
        mcp_server_ids: Array.from(mcpIds),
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
            {initial ? `编辑 ${initial.name}` : "新建 Agent Template"}
          </DialogTitle>
          <DialogDescription>
            模板绑定 system prompt + 模型 + 工具集。所有会话使用此配置。
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="grid grid-cols-[1fr_auto] gap-3 items-end">
            <div className="space-y-1.5">
              <Label htmlFor="tpl-name">名称</Label>
              <Input
                id="tpl-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="default"
                required
              />
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
                className="h-4 w-4 rounded border-border"
              />
              启用
            </label>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="tpl-desc">描述</Label>
            <Input
              id="tpl-desc"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="默认 agent 配置"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="tpl-prompt">System Prompt</Label>
            <textarea
              id="tpl-prompt"
              value={systemPrompt}
              onChange={(e) => setSystemPrompt(e.target.value)}
              rows={5}
              placeholder="You are a helpful assistant. Respond clearly in the user's language."
              className="flex w-full rounded-md border border-input bg-background px-3 py-2 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="tpl-kb" className="flex items-center gap-2">
              <BookOpen className="h-3.5 w-3.5" />
              知识库
            </Label>
            <select
              id="tpl-kb"
              value={kbId}
              onChange={(e) => setKbId(e.target.value)}
              className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
            >
              <option value="">（无）</option>
              {availableKbs
                .filter((k) => k.enabled)
                .map((k) => (
                  <option key={k.id} value={k.id}>{k.name}</option>
                ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <Label className="flex items-center gap-2">
              <Cpu className="h-3.5 w-3.5" />
              LLM 源（点击切换；不选则用全部启用的源）
            </Label>
            {availableLlms.length === 0 ? (
              <p className="rounded-md border border-dashed border-border/60 px-3 py-4 text-center text-sm text-muted-foreground">
                还没有 LLM 源。先在下面新建一个。
              </p>
            ) : (
              <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                {availableLlms.map((s) => {
                  const selected = llmIds.has(s.id);
                  return (
                    <button
                      key={s.id}
                      type="button"
                      onClick={() => toggleLlm(s.id)}
                      disabled={!s.enabled}
                      className={cn(
                        "flex items-start gap-2 rounded-md border px-3 py-2 text-left text-sm transition-colors",
                        selected
                          ? "border-primary bg-primary/10"
                          : "border-border/60 hover:border-border",
                        !s.enabled && "opacity-50",
                      )}
                    >
                      <span className={cn(
                        "mt-0.5 inline-block h-3 w-3 shrink-0 rounded-sm border",
                        selected ? "border-primary bg-primary" : "border-border",
                      )} />
                      <span className="flex-1 min-w-0">
                        <div className="font-medium truncate">{s.name}</div>
                        <div className="text-xs text-muted-foreground truncate">
                          {s.provider}{s.default_model ? ` · ${s.default_model}` : ""}
                        </div>
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <div className="space-y-1.5">
            <Label className="flex items-center gap-2">
              <Wrench className="h-3.5 w-3.5" />
              MCP 工具（点击切换）
            </Label>
            {availableMcps.length === 0 ? (
              <p className="rounded-md border border-dashed border-border/60 px-3 py-4 text-center text-sm text-muted-foreground">
                还没有 MCP server。先在下面新建一个。
              </p>
            ) : (
              <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                {availableMcps.map((m) => {
                  const selected = mcpIds.has(m.id);
                  return (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => toggleMcp(m.id)}
                      disabled={!m.enabled}
                      className={cn(
                        "flex items-start gap-2 rounded-md border px-3 py-2 text-left text-sm transition-colors",
                        selected
                          ? "border-primary bg-primary/10"
                          : "border-border/60 hover:border-border",
                        !m.enabled && "opacity-50",
                      )}
                    >
                      <span className={cn(
                        "mt-0.5 inline-block h-3 w-3 shrink-0 rounded-sm border",
                        selected ? "border-primary bg-primary" : "border-border",
                      )} />
                      <span className="flex-1 min-w-0">
                        <div className="font-medium truncate">{m.name}</div>
                        <div className="text-xs text-muted-foreground truncate">{m.transport}</div>
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          {error && <p className="text-sm text-destructive">{error}</p>}

          <DialogFooter className="gap-2">
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              取消
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting ? "保存中…" : "保存"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}