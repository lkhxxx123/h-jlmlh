"use client";
import { Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Plus } from "lucide-react";
import { WidgetAgentTable } from "./WidgetAgentTable";
import type { WidgetAgent } from "@/lib/types/admin";

interface Props {
  agents: WidgetAgent[];
  onCreate: () => void;
  onEdit: (a: WidgetAgent) => void;
  onDelete: (a: WidgetAgent) => void;
  onToggleEnabled: (a: WidgetAgent, enabled: boolean) => void;
}

export function WidgetAgentSection({ agents, onCreate, onEdit, onDelete, onToggleEnabled }: Props) {
  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-base font-semibold flex items-center gap-2">
            <Sparkles className="h-4 w-4" />
            Widget Agent
          </h2>
          <p className="text-xs text-muted-foreground mt-0.5">
            访客对话的独立配置（system prompt / MCP / LLM 源 / 知识库）。
            与主用户 agent_template 解耦，避免互相牵连。
          </p>
        </div>
        <Button size="sm" onClick={onCreate}>
          <Plus className="mr-1 h-3.5 w-3.5" />
          新建
        </Button>
      </div>
      <WidgetAgentTable
        agents={agents}
        onEdit={onEdit}
        onDelete={onDelete}
        onToggleEnabled={onToggleEnabled}
      />
      {/* 一键嵌入说明 —— 比 token 路径简单太多，所以单列出来 */}
      <details className="rounded-md border bg-muted/30 px-3 py-2 text-xs">
        <summary className="cursor-pointer font-medium">便捷嵌入方法（点开看）</summary>
        <div className="mt-3 space-y-4 text-muted-foreground">
          {/* 方式 1: 直链 */}
          <div>
            <div className="font-medium text-foreground">方式 1 — 直接分享链接</div>
            <p className="mt-1">
              行里点 <b>"复制链接"</b>，把 <code>/share/&#123;slug&#125;</code> 发给客户即可。最简单，无需任何嵌入代码。
            </p>
          </div>

          {/* 方式 2: iframe 内嵌 */}
          <div>
            <div className="font-medium text-foreground">方式 2 — iframe 嵌入第三方网站</div>
            <p className="mt-1">
              行里点 <b>"iframe"</b> 按钮，把复制出来的 HTML 片段贴到对方网站 <code>&lt;/body&gt;</code> 前即可。
              无需 SDK、无需 token、无需配置 CORS —— iframe 是浏览器天然沙箱。
            </p>
            <pre className="mt-2 overflow-x-auto rounded bg-zinc-900 px-3 py-2 text-[11px] leading-relaxed text-zinc-100">{`<iframe
  src="https://你的域名/share/{slug}"
  width="100%"
  height="600"
  style="border:0; border-radius:12px; max-width:480px;"
  allow="clipboard-write"
  title="在线客服"
></iframe>`}</pre>
            <p className="mt-1">参数说明：</p>
            <ul className="mt-1 space-y-0.5 list-disc list-inside">
              <li><code>height</code> 固定 600px；想更高/矮改这个值</li>
              <li><code>allow="clipboard-write"</code> 允许 iframe 里复制文本</li>
              <li><code>max-width: 480px</code> 桌面端限制宽度，移动端自动撑满</li>
            </ul>
          </div>

          {/* 方式 3: 浮动气泡 */}
          <div>
            <div className="font-medium text-foreground">方式 3 — 右下角悬浮气泡</div>
            <p className="mt-1">把 iframe 包一层 fixed 定位 div，就是右下角悬浮样式：</p>
            <pre className="mt-2 overflow-x-auto rounded bg-zinc-900 px-3 py-2 text-[11px] leading-relaxed text-zinc-100">{`<div style="position:fixed; bottom:20px; right:20px;
            width:380px; height:600px; max-height:calc(100vh - 40px);
            border-radius:12px; overflow:hidden;
            box-shadow:0 8px 32px rgba(0,0,0,0.18); z-index:9999;">
  <iframe src="https://你的域名/share/{slug}"
          width="100%" height="100%"
          style="border:0;" allow="clipboard-write"></iframe>
</div>`}</pre>
          </div>

          {/* 关闭 */}
          <div className="border-t border-border/60 pt-3">
            <div className="font-medium text-foreground">怎么关闭？</div>
            <p className="mt-1">
              关掉某行的 <b>"启用"</b> 开关 → 该 agent 所有访客请求立即 404。<br />
              关掉 <b>"公开"</b> 标志 → <code>/share/&#123;slug&#125;</code> 链接失效，所有 iframe 也跟着失效。
            </p>
          </div>
        </div>
      </details>
    </section>
  );
}