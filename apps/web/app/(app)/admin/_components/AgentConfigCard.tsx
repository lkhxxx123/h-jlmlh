"use client";
import { Pencil, Sparkles, Wrench, BookOpen, Cpu } from "lucide-react";
import { Button } from "@/components/ui/button";
import type {
  AgentTemplate, LlmSource, McpServer, KnowledgeBase,
} from "@/lib/types/admin";

interface Props {
  template: AgentTemplate;
  onEdit: () => void;
  // For displaying attached LLM / MCP / KB names
  allLlms: LlmSource[];
  allMcps: McpServer[];
  allKbs: KnowledgeBase[];
}

export function AgentConfigCard({
  template, onEdit, allLlms, allMcps, allKbs,
}: Props) {
  const attachedLlms = allLlms.filter((s) => template.llm_source_ids.includes(s.id));
  const attachedMcps = allMcps.filter((m) => template.mcp_server_ids.includes(m.id));
  const kb = template.knowledge_base_id
    ? allKbs.find((k) => k.id === template.knowledge_base_id)
    : null;

  return (
    <section className="space-y-3">
      <header className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-muted-foreground" />
          <h2 className="text-base font-semibold">Agent 配置</h2>
          <span className="text-xs text-muted-foreground">（全局生效于所有新会话）</span>
        </div>
        <Button size="sm" onClick={onEdit} className="gap-1">
          <Pencil className="h-3.5 w-3.5" />
          编辑
        </Button>
      </header>

      <div className="rounded-lg border border-border/60 bg-card p-4 space-y-3">
        <div className="flex items-baseline justify-between gap-3">
          <div className="text-sm font-semibold">{template.name}</div>
          <div className="text-xs text-muted-foreground">
            {template.enabled ? "已启用" : "已禁用"}
          </div>
        </div>

        {template.description && (
          <p className="text-sm text-muted-foreground">{template.description}</p>
        )}

        <div className="space-y-1">
          <div className="flex items-center gap-1.5 text-xs font-medium uppercase text-muted-foreground">
            <BookOpen className="h-3 w-3" />
            知识库
          </div>
          <code className="block rounded bg-muted px-2 py-1 text-xs">
            {kb ? kb.name : "（无）"}
          </code>
        </div>

        <div className="space-y-1">
          <div className="flex items-center gap-1.5 text-xs font-medium uppercase text-muted-foreground">
            <Cpu className="h-3 w-3" />
            LLM 源（{attachedLlms.length}）
          </div>
          {attachedLlms.length === 0 ? (
            <p className="text-xs text-muted-foreground">（自动 - 按权重轮询全部启用源）</p>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {attachedLlms.map((s) => (
                <span
                  key={s.id}
                  className="inline-flex items-center gap-1 rounded-md border border-border/60 bg-muted px-2 py-0.5 text-xs"
                >
                  <Cpu className="h-3 w-3" />
                  {s.name}
                  <span className="text-muted-foreground">({s.provider})</span>
                </span>
              ))}
            </div>
          )}
        </div>

        <div className="space-y-1">
          <div className="flex items-center gap-1.5 text-xs font-medium uppercase text-muted-foreground">
            <Wrench className="h-3 w-3" />
            MCP 工具（{attachedMcps.length}）
          </div>
          {attachedMcps.length === 0 ? (
            <p className="text-xs text-muted-foreground">（未启用任何 MCP 工具）</p>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {attachedMcps.map((m) => (
                <span
                  key={m.id}
                  className="inline-flex items-center gap-1 rounded-md border border-border/60 bg-muted px-2 py-0.5 text-xs"
                >
                  <Wrench className="h-3 w-3" />
                  {m.name}
                  <span className="text-muted-foreground">({m.transport})</span>
                </span>
              ))}
            </div>
          )}
        </div>

        <details className="text-sm">
          <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
            查看 System Prompt
          </summary>
          <pre className="mt-2 max-h-60 overflow-auto rounded bg-muted p-3 text-xs whitespace-pre-wrap">
            {template.system_prompt || "（使用默认 chat_default prompt）"}
          </pre>
        </details>
      </div>
    </section>
  );
}