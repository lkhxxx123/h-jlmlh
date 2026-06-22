"use client";
import { KeyRound, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { WidgetTokenTable } from "./WidgetTokenTable";
import type { WidgetToken } from "@/lib/types/admin";

interface Props {
  tokens: WidgetToken[];
  onCreate: () => void;
  onEdit: (t: WidgetToken) => void;
  onDelete: (t: WidgetToken) => void;
  onToggleEnabled: (t: WidgetToken, enabled: boolean) => void;
  apiBase: string;
}

export function WidgetTokenSection({
  tokens, onCreate, onEdit, onDelete, onToggleEnabled, apiBase,
}: Props) {
  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-base font-semibold flex items-center gap-2">
            <KeyRound className="h-4 w-4" />
            Widget Token
          </h2>
          <p className="text-xs text-muted-foreground mt-0.5">
            站点级 API key。每个 token 绑一个 widget agent，
            第三方页面通过 <code>X-Widget-Token</code> 头携带以启动访客对话。
          </p>
        </div>
        <Button size="sm" onClick={onCreate}>
          <Plus className="mr-1 h-3.5 w-3.5" />
          新建
        </Button>
      </div>
      <WidgetTokenTable
        tokens={tokens}
        onEdit={onEdit}
        onDelete={onDelete}
        onToggleEnabled={onToggleEnabled}
        apiBase={apiBase}
      />
      <details className="rounded-md border bg-muted/30 px-3 py-2 text-xs">
        <summary className="cursor-pointer font-medium">使用说明</summary>
        <ol className="mt-2 space-y-1 list-decimal list-inside text-muted-foreground">
          <li>复制 token 行的"嵌入代码"按钮，把 snippet 贴到第三方站点 &lt;body&gt; 末尾。</li>
          <li>默认 floating 模式（右下角悬浮气泡）；改 <code>mount: "inline"</code> 嵌入指定容器。</li>
          <li>同一访客多次打开会复用同一个 session；切 incognito 会创建新 visitor。</li>
          <li>轮换 token 立即使旧 token 失效；历史会话仍可查询。</li>
        </ol>
      </details>
    </section>
  );
}