"use client";
import { Pencil, Trash2, Copy, Check, Code } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useState } from "react";
import type { WidgetToken } from "@/lib/types/admin";

interface Props {
  tokens: WidgetToken[];
  onEdit: (t: WidgetToken) => void;
  onDelete: (t: WidgetToken) => void;
  onToggleEnabled: (t: WidgetToken, enabled: boolean) => void;
  apiBase: string;
}

export function WidgetTokenTable({ tokens, onEdit, onDelete, onToggleEnabled, apiBase }: Props) {
  const [copiedId, setCopiedId] = useState<string | null>(null);

  if (tokens.length === 0) {
    return (
      <div className="rounded-md border border-dashed p-6 text-sm text-muted-foreground text-center">
        暂无 Widget Token。先创建一个供第三方站点嵌入使用。
      </div>
    );
  }

  async function copyEmbedSnippet(t: WidgetToken) {
    // The API lives under /api/v1 (apiBase), the widget bundle under
    // /widget/chat-widget.js. Strip the /api/v1 suffix and append the
    // bundle path so the snippet works for any apiBase that follows the
    // standard layout.
    const bundleUrl = apiBase.replace(/\/api\/v\d+\/?$/, "") + "/widget/chat-widget.js";
    const snippet = `<script src="${bundleUrl}"></script>
<script>
  ChatWidget.mount({
    token: "${t.token}",
    mount: "floating",
  });
</script>`;
    try {
      await navigator.clipboard.writeText(snippet);
      setCopiedId(t.id);
      setTimeout(() => setCopiedId(null), 1500);
    } catch {
      /* noop */
    }
  }

  return (
    <div className="rounded-md border">
      <table className="w-full text-sm">
        <thead className="bg-muted/50 text-xs uppercase text-muted-foreground">
          <tr>
            <th className="px-3 py-2 text-left">名称</th>
            <th className="px-3 py-2 text-left">站点</th>
            <th className="px-3 py-2 text-left">绑 Agent</th>
            <th className="px-3 py-2 text-left">会话数</th>
            <th className="px-3 py-2 text-left">启用</th>
            <th className="px-3 py-2 text-right">操作</th>
          </tr>
        </thead>
        <tbody>
          {tokens.map((t) => (
            <tr key={t.id} className="border-t">
              <td className="px-3 py-2 font-medium">{t.name}</td>
              <td className="px-3 py-2 text-muted-foreground truncate max-w-[200px]">
                {t.site_url || "—"}
              </td>
              <td className="px-3 py-2 text-xs">
                {t.widget_agent_name ?? t.widget_agent_id.slice(0, 8)}
              </td>
              <td className="px-3 py-2 text-xs text-muted-foreground">
                {t.session_count}
              </td>
              <td className="px-3 py-2">
                <input
                  type="checkbox"
                  checked={t.enabled}
                  onChange={(e: React.ChangeEvent<HTMLInputElement>) => onToggleEnabled(t, e.target.checked)}
                  className="h-4 w-4 rounded border-border"
                  aria-label={`${t.enabled ? "禁用" : "启用"} ${t.name}`}
                />
              </td>
              <td className="px-3 py-2 text-right space-x-1">
                <Button
                  variant="ghost" size="sm"
                  onClick={() => copyEmbedSnippet(t)}
                  title="复制嵌入代码"
                >
                  {copiedId === t.id
                    ? <Check className="h-3.5 w-3.5 text-emerald-500" />
                    : <Code className="h-3.5 w-3.5" />}
                </Button>
                <Button variant="ghost" size="sm" onClick={() => onEdit(t)}>
                  <Pencil className="h-3.5 w-3.5" />
                </Button>
                <Button variant="ghost" size="sm" onClick={() => onDelete(t)}>
                  <Trash2 className="h-3.5 w-3.5 text-destructive" />
                </Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}