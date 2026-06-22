"use client";
import Link from "next/link";
import {
  useEffect, useMemo, useRef, useState,
} from "react";
import { useRouter } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Loader2, MessageSquare, Pencil, Plus, Search, Settings, Trash2,
} from "lucide-react";
import { conversationsApi } from "@/lib/api/conversations";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter,
  DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import type { Conversation } from "@jlmlh/shared-types";

export function ConversationList({
  activeId,
  isAdmin = false,
}: {
  activeId?: string;
  isAdmin?: boolean;
}) {
  const qc = useQueryClient();
  const router = useRouter();
  const { data, isLoading } = useQuery({
    queryKey: ["conversations"],
    queryFn: conversationsApi.list,
  });

  const create = useMutation({
    mutationFn: () => conversationsApi.create({ title: "New conversation" }),
    onSuccess: (c: Conversation) => {
      qc.invalidateQueries({ queryKey: ["conversations"] });
      window.location.href = `/chat/${c.id}`;
    },
  });

  // ----- search ---------------------------------------------------------
  const [query, setQuery] = useState("");
  const filtered = useMemo(
    () =>
      (data ?? []).filter((c) =>
        c.title.toLowerCase().includes(query.trim().toLowerCase()),
      ),
    [data, query],
  );

  // ----- rename (inline edit) ------------------------------------------
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState("");
  const editInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (editingId !== null && editInputRef.current) {
      editInputRef.current.focus();
      editInputRef.current.select();
    }
  }, [editingId]);

  const rename = useMutation({
    mutationFn: ({ id, title }: { id: string; title: string }) =>
      conversationsApi.update(id, { title }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["conversations"] }),
    onSettled: () => setEditingId(null),
  });

  const startEdit = (c: Conversation) => {
    setEditingId(c.id);
    setEditingTitle(c.title);
  };

  const commitEdit = () => {
    if (editingId === null) return;
    const trimmed = editingTitle.trim();
    if (trimmed && trimmed !== data?.find((c) => c.id === editingId)?.title) {
      rename.mutate({ id: editingId, title: trimmed });
    } else {
      setEditingId(null);
    }
  };

  // ----- delete (confirmation dialog) ----------------------------------
  const [pendingDelete, setPendingDelete] = useState<Conversation | null>(null);

  const deleteMut = useMutation({
    mutationFn: (id: string) => conversationsApi.delete(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["conversations"] });
      // If the user just deleted the conversation they're currently
      // looking at, kick them back to the home page — which then
      // auto-routes to the next first conversation (or shows the
      // empty-state CTA). Avoids a stale 404 on the deleted id.
      if (pendingDelete?.id === activeId) {
        router.replace("/");
      }
      setPendingDelete(null);
    },
  });

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2 px-2">
      <div className="shrink-0 space-y-1 pt-1">
        <Button
          variant="outline"
          className="w-full justify-start gap-2 rounded-lg"
          onClick={() => create.mutate()}
          disabled={create.isPending}
        >
          <Plus className="h-4 w-4" />
          {create.isPending ? "创建中…" : "新建会话"}
        </Button>
        {isAdmin && (
          <Link
            href="/admin"
            className="flex items-center gap-2 rounded-lg px-3 py-2 text-sm text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
          >
            <Settings className="h-4 w-4" />
            管理后台
          </Link>
        )}
        <div className="relative pt-1">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="搜索会话…"
            className="h-8 pl-7 text-xs"
          />
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {isLoading ? (
          <p className="px-3 py-2 text-sm text-muted-foreground">加载中…</p>
        ) : !data?.length ? (
          <div className="flex flex-col items-center gap-2 px-4 py-8 text-center">
            <MessageSquare className="h-6 w-6 text-muted-foreground/50" />
            <p className="text-sm text-muted-foreground">还没有会话</p>
            <p className="text-xs text-muted-foreground/70">点击上方按钮开始</p>
          </div>
        ) : !filtered.length ? (
          <p className="px-3 py-2 text-sm text-muted-foreground">
            没有匹配「{query.trim()}」的会话
          </p>
        ) : (
          <ul className="space-y-0.5">
            {filtered.map((c) => {
              const isActive = activeId === c.id;
              const isEditing = editingId === c.id;
              return (
                <li key={c.id}>
                  <div
                    className={cn(
                      "group relative flex items-center rounded-lg transition-colors",
                      isActive
                        ? "bg-muted font-medium text-foreground"
                        : "text-muted-foreground hover:bg-muted hover:text-foreground",
                      isEditing && "bg-muted",
                    )}
                  >
                    {isEditing ? (
                      <Input
                        ref={editInputRef}
                        value={editingTitle}
                        onChange={(e) => setEditingTitle(e.target.value)}
                        onBlur={commitEdit}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            commitEdit();
                          } else if (e.key === "Escape") {
                            setEditingId(null);
                          }
                        }}
                        onClick={(e) => e.preventDefault()}
                        className="h-8 border-0 bg-transparent px-3 text-sm shadow-none focus-visible:ring-1 focus-visible:ring-ring"
                      />
                    ) : (
                      <>
                        <Link
                          href={`/chat/${c.id}`}
                          className="block flex-1 truncate px-3 py-2 text-sm"
                        >
                          {c.title}
                        </Link>
                        <div
                          className={cn(
                            "flex shrink-0 items-center gap-0.5 pr-1 transition-opacity",
                            // Active item keeps icons always visible so the
                            // entry points are discoverable on the row you
                            // already have open. Hover reveals on others.
                            isActive ? "opacity-100" : "opacity-0 group-hover:opacity-100",
                          )}
                        >
                          <Button
                            variant="ghost"
                            size="icon"
                            className="h-7 w-7 text-muted-foreground hover:text-foreground"
                            onClick={(e) => {
                              e.preventDefault();
                              e.stopPropagation();
                              startEdit(c);
                            }}
                            aria-label="重命名会话"
                            title="重命名"
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="h-7 w-7 text-muted-foreground hover:text-destructive"
                            onClick={(e) => {
                              e.preventDefault();
                              e.stopPropagation();
                              setPendingDelete(c);
                            }}
                            aria-label="删除会话"
                            title="删除"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </div>
                      </>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <Dialog
        open={pendingDelete !== null}
        onOpenChange={(open) => !open && setPendingDelete(null)}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>删除会话</DialogTitle>
            <DialogDescription>
              删除会话「{pendingDelete?.title ?? ""}」将一并删除所有消息，无法撤销。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="ghost"
              onClick={() => setPendingDelete(null)}
              disabled={deleteMut.isPending}
            >
              取消
            </Button>
            <Button
              variant="destructive"
              onClick={() => pendingDelete && deleteMut.mutate(pendingDelete.id)}
              disabled={deleteMut.isPending}
            >
              {deleteMut.isPending && <Loader2 className="h-4 w-4 animate-spin" />}
              删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}