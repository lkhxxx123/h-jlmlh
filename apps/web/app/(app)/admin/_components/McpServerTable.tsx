"use client";
import { Plus, Pencil, Trash2, Wrench } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { McpServer } from "@/lib/types/admin";

interface Props {
  servers: McpServer[];
  onCreate: () => void;
  onEdit: (s: McpServer) => void;
  onDelete: (s: McpServer) => void;
  onToggleEnabled: (s: McpServer) => void;
  pendingId?: string | null;
}

export function McpServerTable({ servers, onCreate, onEdit, onDelete, onToggleEnabled, pendingId }: Props) {
  return (
    <section className="space-y-3">
      <header className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Wrench className="h-4 w-4 text-muted-foreground" />
          <h2 className="text-base font-semibold">MCP Servers</h2>
          <span className="text-xs text-muted-foreground">({servers.length})</span>
        </div>
        <Button size="sm" onClick={onCreate} className="gap-1">
          <Plus className="h-3.5 w-3.5" />
          新建
        </Button>
      </header>

      {servers.length === 0 ? (
        <div className="rounded-lg border border-dashed border-border/60 px-4 py-8 text-center text-sm text-muted-foreground">
          还没有 MCP server。点击"新建"添加第一个。
        </div>
      ) : (
        <div className="overflow-hidden rounded-lg border border-border/60">
          <table className="w-full text-sm">
            <thead className="bg-muted/40 text-xs uppercase text-muted-foreground">
              <tr>
                <th className="px-3 py-2 text-left font-medium">名称</th>
                <th className="px-3 py-2 text-left font-medium">传输</th>
                <th className="px-3 py-2 text-left font-medium">env</th>
                <th className="px-3 py-2 text-left font-medium">启用</th>
                <th className="px-3 py-2 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/40">
              {servers.map((s) => (
                <tr key={s.id} className="hover:bg-muted/30">
                  <td className="px-3 py-2">
                    <div className="font-medium">{s.name}</div>
                    {s.description && (
                      <div className="text-xs text-muted-foreground">{s.description}</div>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <code className="rounded bg-muted px-1.5 py-0.5 text-xs">{s.transport}</code>
                  </td>
                  <td className="px-3 py-2 text-xs text-muted-foreground">
                    {s.env_names.length === 0 ? "—" : s.env_names.join(", ")}
                  </td>
                  <td className="px-3 py-2">
                    <button
                      type="button"
                      role="switch"
                      aria-checked={s.enabled}
                      aria-label={s.enabled ? "停用" : "启用"}
                      disabled={pendingId === s.id}
                      onClick={() => onToggleEnabled(s)}
                      className={cn(
                        "relative inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full border border-transparent transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:cursor-not-allowed disabled:opacity-50",
                        s.enabled ? "bg-emerald-500" : "bg-zinc-300 dark:bg-zinc-600",
                      )}
                    >
                      <span
                        className={cn(
                          "pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow ring-0 transition-transform",
                          s.enabled ? "translate-x-4" : "translate-x-0.5",
                        )}
                      />
                    </button>
                  </td>
                  <td className="px-3 py-2 text-right">
                    <div className="inline-flex gap-1">
                      <Button
                        variant="ghost" size="icon"
                        onClick={() => onEdit(s)} aria-label="编辑"
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        variant="ghost" size="icon"
                        onClick={() => onDelete(s)} aria-label="删除"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}