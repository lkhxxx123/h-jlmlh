"use client";
import { useState } from "react";
import { Code, Copy, ExternalLink, Pencil, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { WidgetAgent } from "@/lib/types/admin";

interface Props {
  agents: WidgetAgent[];
  onEdit: (a: WidgetAgent) => void;
  onDelete: (a: WidgetAgent) => void;
  onToggleEnabled: (a: WidgetAgent, enabled: boolean) => void;
}

export function WidgetAgentTable({ agents, onEdit, onDelete, onToggleEnabled }: Props) {
  if (agents.length === 0) {
    return (
      <div className="rounded-md border border-dashed p-6 text-sm text-muted-foreground text-center">
        暂无 Widget Agent。先创建一个供访客对话使用。
      </div>
    );
  }
  return (
    <div className="rounded-md border">
      <table className="w-full text-sm">
        <thead className="bg-muted/50 text-xs uppercase text-muted-foreground">
          <tr>
            <th className="px-3 py-2 text-left">名称</th>
            <th className="px-3 py-2 text-left">描述</th>
            <th className="px-3 py-2 text-left">MCP / LLM</th>
            <th className="px-3 py-2 text-left">公开链接</th>
            <th className="px-3 py-2 text-left">启用</th>
            <th className="px-3 py-2 text-right">操作</th>
          </tr>
        </thead>
        <tbody>
          {agents.map((a) => (
            <AgentRow
              key={a.id}
              agent={a}
              onEdit={onEdit}
              onDelete={onDelete}
              onToggleEnabled={onToggleEnabled}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function AgentRow({
  agent, onEdit, onDelete, onToggleEnabled,
}: {
  agent: WidgetAgent;
  onEdit: (a: WidgetAgent) => void;
  onDelete: (a: WidgetAgent) => void;
  onToggleEnabled: (a: WidgetAgent, enabled: boolean) => void;
}) {
  const [copied, setCopied] = useState<"link" | "iframe" | null>(null);
  const shareUrl = agent.share_slug
    ? `${typeof window !== "undefined" ? window.location.origin : ""}/share/${agent.share_slug}`
    : null;

  /** Ready-to-paste <iframe> snippet. The host site just needs to drop
   *  this in — no SDK, no token, no JS to wire up. Sized for desktop
   *  with a sane max-width; mobile will fill the column naturally. */
  function iframeSnippet(url: string): string {
    return `<iframe
  src="${url}"
  width="100%"
  height="600"
  style="border:0; border-radius:12px; max-width:480px;"
  allow="clipboard-write"
  title="在线客服"
></iframe>`;
  }

  async function copyToClipboard(text: string, kind: "link" | "iframe") {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(kind);
      setTimeout(() => setCopied(null), 1500);
    } catch {
      // Clipboard API can be denied in some browsers (e.g. older Safari
      // without HTTPS). Fall back to a prompt so the admin can copy
      // manually instead of silently failing.
      window.prompt("复制此内容:", text);
    }
  }

  function copyShareUrl() {
    if (!shareUrl) return;
    copyToClipboard(shareUrl, "link");
  }

  function copyIframeSnippet() {
    if (!shareUrl) return;
    copyToClipboard(iframeSnippet(shareUrl), "iframe");
  }

  return (
    <tr className="border-t">
      <td className="px-3 py-2 font-medium">{agent.name}</td>
      <td className="px-3 py-2 text-muted-foreground">{agent.description || "—"}</td>
      <td className="px-3 py-2 text-xs text-muted-foreground">
        {agent.mcp_server_ids.length} MCP · {agent.llm_source_ids.length} LLM
      </td>
      <td className="px-3 py-2">
        {!agent.is_public ? (
          <span className="text-xs text-muted-foreground">未开启</span>
        ) : !shareUrl ? (
          <span className="text-xs text-muted-foreground">生成中…</span>
        ) : (
          <div className="flex items-center gap-1">
            <button
              onClick={copyShareUrl}
              className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
              aria-label="复制公开对话链接"
            >
              <Copy className="h-3.5 w-3.5" />
              {copied === "link" ? "已复制" : "复制链接"}
            </button>
            <button
              onClick={copyIframeSnippet}
              className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
              aria-label="复制 iframe 嵌入代码"
              title="复制可粘贴到第三方网站的 iframe 片段"
            >
              <Code className="h-3.5 w-3.5" />
              {copied === "iframe" ? "已复制" : "iframe"}
            </button>
            <a
              href={shareUrl}
              target="_blank"
              rel="noreferrer"
              className="text-muted-foreground hover:text-foreground"
              aria-label="在新窗口打开对话"
            >
              <ExternalLink className="h-3.5 w-3.5" />
            </a>
          </div>
        )}
      </td>
      <td className="px-3 py-2">
        <input
          type="checkbox"
          checked={agent.enabled}
          onChange={(e: React.ChangeEvent<HTMLInputElement>) => onToggleEnabled(agent, e.target.checked)}
          className="h-4 w-4 rounded border-border"
          aria-label={`${agent.enabled ? "禁用" : "启用"} ${agent.name}`}
        />
      </td>
      <td className="px-3 py-2 text-right">
        <Button variant="ghost" size="sm" onClick={() => onEdit(agent)}>
          <Pencil className="h-3.5 w-3.5" />
        </Button>
        <Button variant="ghost" size="sm" onClick={() => onDelete(agent)}>
          <Trash2 className="h-3.5 w-3.5 text-destructive" />
        </Button>
      </td>
    </tr>
  );
}