"use client";
import { Plus, Pencil, Trash2, BookOpen } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { KnowledgeBase } from "@/lib/types/admin";

interface Props {
  knowledgeBases: KnowledgeBase[];
  onCreate: () => void;
  onEdit: (kb: KnowledgeBase) => void;
  onDelete: (kb: KnowledgeBase) => void;
}

export function KnowledgeBaseTable({ knowledgeBases, onCreate, onEdit, onDelete }: Props) {
  return (
    <section className="space-y-3">
      <header className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <BookOpen className="h-4 w-4 text-muted-foreground" />
          <h2 className="text-base font-semibold">知识库</h2>
          <span className="text-xs text-muted-foreground">({knowledgeBases.length})</span>
        </div>
        <Button size="sm" onClick={onCreate} className="gap-1">
          <Plus className="h-3.5 w-3.5" />
          新建
        </Button>
      </header>

      {knowledgeBases.length === 0 ? (
        <div className="rounded-lg border border-dashed border-border/60 px-4 py-8 text-center text-sm text-muted-foreground">
          还没有知识库。点击"新建"添加第一个。
        </div>
      ) : (
        <div className="overflow-hidden rounded-lg border border-border/60">
          <table className="w-full text-sm">
            <thead className="bg-muted/40 text-xs uppercase text-muted-foreground">
              <tr>
                <th className="px-3 py-2 text-left font-medium">名称</th>
                <th className="px-3 py-2 text-left font-medium">API URL</th>
                <th className="px-3 py-2 text-left font-medium">Key</th>
                <th className="px-3 py-2 text-left font-medium">启用</th>
                <th className="px-3 py-2 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/40">
              {knowledgeBases.map((kb) => (
                <tr key={kb.id} className="hover:bg-muted/30">
                  <td className="px-3 py-2">
                    <div className="font-medium">{kb.name}</div>
                    {kb.description && (
                      <div className="text-xs text-muted-foreground">{kb.description}</div>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <code className="rounded bg-muted px-1.5 py-0.5 text-xs">{kb.api_url}</code>
                  </td>
                  <td className="px-3 py-2">
                    {kb.has_api_key ? (
                      <code className="text-xs text-muted-foreground">已设置</code>
                    ) : (
                      <code className="text-xs text-muted-foreground">—</code>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <span className={cn(
                      "inline-block h-2 w-2 rounded-full",
                      kb.enabled ? "bg-emerald-500" : "bg-zinc-400",
                    )} aria-label={kb.enabled ? "已启用" : "已禁用"} />
                  </td>
                  <td className="px-3 py-2 text-right">
                    <div className="inline-flex gap-1">
                      <Button
                        variant="ghost" size="icon"
                        onClick={() => onEdit(kb)} aria-label="编辑"
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        variant="ghost" size="icon"
                        onClick={() => onDelete(kb)} aria-label="删除"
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