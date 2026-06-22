"use client";
import { Plus, Pencil, Trash2, Cpu, RefreshCw, ZapOff } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { LlmSource } from "@/lib/types/admin";

interface Props {
  sources: LlmSource[];
  onCreate: () => void;
  onEdit: (src: LlmSource) => void;
  onDelete: (src: LlmSource) => void;
  onTest: (src: LlmSource) => void;
  onResetHealth: (src: LlmSource) => void;
}

/** Health summary string + color. Shows success rate, success/failure
 * counts, and circuit state if open. Mirrors what admins want to see
 * at a glance when diagnosing load balancing issues. */
function healthBadge(s: LlmSource): { text: string; tone: string } {
  if (s.circuit_open_until) {
    const opens = new Date(s.circuit_open_until).getTime();
    if (opens > Date.now()) {
      return {
        text: `熔断中（${s.consecutive_failures} 连失）`,
        tone: "text-rose-600 dark:text-rose-400",
      };
    }
  }
  const total = s.success_count + s.failure_count;
  if (total === 0) {
    return { text: "—", tone: "text-muted-foreground" };
  }
  const rate = Math.round((s.success_count / total) * 100);
  const tone =
    rate >= 95 ? "text-emerald-600 dark:text-emerald-400"
    : rate >= 80 ? "text-amber-600 dark:text-amber-400"
    : "text-rose-600 dark:text-rose-400";
  return {
    text: `${rate}% · ${s.success_count}✓ ${s.failure_count}✗`,
    tone,
  };
}

export function LlmSourceTable({ sources, onCreate, onEdit, onDelete, onTest, onResetHealth }: Props) {
  return (
    <section className="space-y-3">
      <header className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Cpu className="h-4 w-4 text-muted-foreground" />
          <h2 className="text-base font-semibold">LLM 源</h2>
          <span className="text-xs text-muted-foreground">({sources.length})</span>
        </div>
        <Button size="sm" onClick={onCreate} className="gap-1">
          <Plus className="h-3.5 w-3.5" />
          新建
        </Button>
      </header>

      {sources.length === 0 ? (
        <div className="rounded-lg border border-dashed border-border/60 px-4 py-8 text-center text-sm text-muted-foreground">
          还没有 LLM 源。点击"新建"添加；或重启服务让系统从环境变量自动 seed。
        </div>
      ) : (
        <div className="overflow-hidden rounded-lg border border-border/60">
          <table className="w-full text-sm">
            <thead className="bg-muted/40 text-xs uppercase text-muted-foreground">
              <tr>
                <th className="px-3 py-2 text-left font-medium">名称</th>
                <th className="px-3 py-2 text-left font-medium">Provider</th>
                <th className="px-3 py-2 text-left font-medium">默认模型</th>
                <th className="px-3 py-2 text-right font-medium">权重</th>
                <th className="px-3 py-2 text-left font-medium">Key</th>
                <th className="px-3 py-2 text-left font-medium">启用</th>
                <th className="px-3 py-2 text-left font-medium">健康度</th>
                <th className="px-3 py-2 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/40">
              {sources.map((s) => {
                const hb = healthBadge(s);
                return (
                  <tr key={s.id} className="hover:bg-muted/30">
                    <td className="px-3 py-2">
                      <div className="font-medium">{s.name}</div>
                      {s.base_url && (
                        <div className="text-xs text-muted-foreground">{s.base_url}</div>
                      )}
                    </td>
                    <td className="px-3 py-2">
                      <span className={cn(
                        "inline-block rounded-full px-2 py-0.5 text-xs font-medium",
                        s.provider === "anthropic"
                          ? "bg-violet-100 text-violet-700 dark:bg-violet-900/40 dark:text-violet-300"
                          : "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300",
                      )}>
                        {s.provider}
                      </span>
                    </td>
                    <td className="px-3 py-2">
                      <code className="rounded bg-muted px-1.5 py-0.5 text-xs">
                        {s.default_model ?? "—"}
                      </code>
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">{s.weight}</td>
                    <td className="px-3 py-2">
                      <code className="text-xs text-muted-foreground">
                        {s.has_api_key ? "已设置" : "—"}
                      </code>
                    </td>
                    <td className="px-3 py-2">
                      <span className={cn(
                        "inline-block h-2 w-2 rounded-full",
                        s.enabled ? "bg-emerald-500" : "bg-zinc-400",
                      )} aria-label={s.enabled ? "已启用" : "已禁用"} />
                    </td>
                    <td className="px-3 py-2">
                      <span className={cn("text-xs", hb.tone)} title={s.last_error ?? ""}>
                        {hb.text}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-right">
                      <div className="inline-flex gap-1">
                        <Button
                          variant="ghost" size="icon"
                          onClick={() => onTest(s)}
                          aria-label="测试连接"
                          title="测试连接"
                        >
                          <RefreshCw className="h-3.5 w-3.5" />
                        </Button>
                        <Button
                          variant="ghost" size="icon"
                          onClick={() => onResetHealth(s)}
                          aria-label="重置健康状态"
                          title="重置健康状态"
                          disabled={s.success_count === 0 && s.failure_count === 0}
                        >
                          <ZapOff className="h-3.5 w-3.5" />
                        </Button>
                        <Button
                          variant="ghost" size="icon"
                          onClick={() => onEdit(s)}
                          aria-label="编辑"
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </Button>
                        <Button
                          variant="ghost" size="icon"
                          onClick={() => onDelete(s)}
                          aria-label="删除"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}