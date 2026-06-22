"use client";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { adminApi } from "@/lib/api/admin";
import { Button } from "@/components/ui/button";
import { ChatLogShell } from "./_components/ChatLogSidebar";
import { ChevronLeft, ChevronRight, RefreshCw, Search } from "lucide-react";
import type { ChatLogListFilters, ChatLogSource } from "@/lib/types/admin";
import { cn } from "@/lib/utils";

const SOURCE_OPTIONS: { value: "" | ChatLogSource; label: string }[] = [
  { value: "", label: "全部" },
  { value: "login", label: "登录用户" },
  { value: "public_share", label: "公开分享" },
  { value: "widget_embed", label: "嵌入式 Widget" },
];

const PAGE_SIZE = 50;

/** Pretty-print a source enum for the table badge. */
function sourceLabel(s: ChatLogSource): { text: string; tone: string } {
  switch (s) {
    case "login": return { text: "登录", tone: "bg-blue-500/10 text-blue-700 dark:text-blue-300" };
    case "public_share": return { text: "公开分享", tone: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300" };
    case "widget_embed": return { text: "嵌入 Widget", tone: "bg-amber-500/10 text-amber-700 dark:text-amber-300" };
  }
}

function formatTime(iso: string): string {
  // YYYY-MM-DD HH:mm in local time. Avoid date-fns dep — admin
  // table doesn't need relative time, absolute is fine.
  const d = new Date(iso);
  const pad = (n: number) => n.toString().padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export default function ChatLogPage() {
  const [q, setQ] = useState("");
  const [draftQ, setDraftQ] = useState("");
  const [source, setSource] = useState<"" | ChatLogSource>("");
  const [userEmail, setUserEmail] = useState("");
  const [visitorId, setVisitorId] = useState("");
  const [offset, setOffset] = useState(0);

  const filters: ChatLogListFilters = {
    limit: PAGE_SIZE,
    offset,
    ...(q ? { q } : {}),
    ...(source ? { source } : {}),
    ...(userEmail ? { user_email: userEmail } : {}),
    ...(visitorId ? { visitor_id: visitorId } : {}),
  };

  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: ["admin", "chat-log", filters],
    queryFn: () => adminApi.listChatLog(filters),
    placeholderData: (prev) => prev,
  });

  const total = data?.total ?? 0;
  const items = data?.items ?? [];
  const page = Math.floor(offset / PAGE_SIZE) + 1;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  function applyFilters(e?: React.FormEvent) {
    e?.preventDefault();
    setQ(draftQ);
    setOffset(0);
  }
  function clearFilters() {
    setDraftQ("");
    setQ("");
    setSource("");
    setUserEmail("");
    setVisitorId("");
    setOffset(0);
  }
  function goPage(next: number) {
    setOffset(Math.max(0, Math.min(total - 1, next * PAGE_SIZE)));
  }

  return (
    <ChatLogShell activeKey="list">
      <div className="space-y-4">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-xl font-semibold">对话记录</h1>
            <p className="mt-0.5 text-xs text-muted-foreground">
              所有用户的对话审计日志 — 搜索 / 筛选 / 查阅历史会话
            </p>
          </div>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => refetch()}
            disabled={isFetching}
          >
            <RefreshCw className={cn("h-4 w-4", isFetching && "animate-spin")} />
            刷新
          </Button>
        </div>

        {/* Filter bar */}
        <form
          onSubmit={applyFilters}
          className="grid grid-cols-1 gap-2 rounded-lg border border-border/60 bg-muted/20 p-3 sm:grid-cols-2 lg:grid-cols-5"
        >
          <div className="relative sm:col-span-2 lg:col-span-2">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
            <input
              type="text"
              value={draftQ}
              onChange={(e) => setDraftQ(e.target.value)}
              placeholder="搜索标题或首条用户消息"
              className="w-full rounded-md border border-border/60 bg-background pl-8 pr-2 py-1.5 text-sm outline-none focus:border-primary/40"
            />
          </div>
          <select
            value={source}
            onChange={(e) => { setSource(e.target.value as "" | ChatLogSource); setOffset(0); }}
            className="rounded-md border border-border/60 bg-background px-2 py-1.5 text-sm outline-none focus:border-primary/40"
          >
            {SOURCE_OPTIONS.map((o) => (
              <option key={o.value || "all"} value={o.value}>{o.label}</option>
            ))}
          </select>
          <input
            type="text"
            value={userEmail}
            onChange={(e) => setUserEmail(e.target.value)}
            placeholder="用户邮箱（登录）"
            className="rounded-md border border-border/60 bg-background px-2 py-1.5 text-sm outline-none focus:border-primary/40"
          />
          <input
            type="text"
            value={visitorId}
            onChange={(e) => setVisitorId(e.target.value)}
            placeholder="访客 ID"
            className="rounded-md border border-border/60 bg-background px-2 py-1.5 text-sm outline-none focus:border-primary/40"
          />
          <div className="flex items-center gap-2 sm:col-span-2 lg:col-span-5 lg:justify-end">
            {(q || source || userEmail || visitorId) && (
              <button
                type="button"
                onClick={clearFilters}
                className="text-xs text-muted-foreground hover:text-foreground"
              >
                清除筛选
              </button>
            )}
            <Button type="submit" size="sm" variant="outline">
              <Search className="h-3.5 w-3.5" />
              搜索
            </Button>
          </div>
        </form>

        {/* Result count */}
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span>
            共 <span className="font-medium text-foreground">{total}</span> 条
            {isFetching && !isLoading ? "（刷新中…）" : ""}
          </span>
          {total > PAGE_SIZE && (
            <span>第 {page} / {totalPages} 页</span>
          )}
        </div>

        {/* Table */}
        {isLoading ? (
          <div className="rounded-lg border border-border/60 p-8 text-center text-sm text-muted-foreground">
            加载中…
          </div>
        ) : error ? (
          <div className="rounded-lg border border-dashed border-border/60 p-8 text-center text-sm text-muted-foreground">
            加载失败 — 请检查网络或重新登录
          </div>
        ) : items.length === 0 ? (
          <div className="rounded-lg border border-dashed border-border/60 p-8 text-center text-sm text-muted-foreground">
            没有匹配的对话记录
          </div>
        ) : (
          <div className="overflow-hidden rounded-lg border border-border/60">
            <table className="w-full text-sm">
              <thead className="bg-muted/30 text-xs uppercase tracking-wide text-muted-foreground">
                <tr>
                  <th className="px-3 py-2 text-left font-medium">来源</th>
                  <th className="px-3 py-2 text-left font-medium">标题</th>
                  <th className="px-3 py-2 text-left font-medium">用户/访客</th>
                  <th className="px-3 py-2 text-left font-medium">Agent</th>
                  <th className="px-3 py-2 text-left font-medium">最后消息</th>
                  <th className="px-3 py-2 text-right font-medium">条数</th>
                  <th className="px-3 py-2 text-right font-medium">更新时间</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/40">
                {items.map((it) => {
                  const badge = sourceLabel(it.source);
                  return (
                    <tr
                      key={`${it.source}:${it.id}`}
                      className="hover:bg-muted/30"
                    >
                      <td className="px-3 py-2">
                        <Link
                          href={`/admin/chat-log/${it.source}/${it.id}` as never}
                          className={cn(
                            "inline-flex items-center rounded px-1.5 py-0.5 text-xs",
                            badge.tone,
                          )}
                        >
                          {badge.text}
                        </Link>
                      </td>
                      <td className="max-w-[12rem] truncate px-3 py-2">
                        <Link
                          href={`/admin/chat-log/${it.source}/${it.id}` as never}
                          className="hover:underline"
                          title={it.title}
                        >
                          {it.title}
                        </Link>
                      </td>
                      <td className="max-w-[14rem] truncate px-3 py-2 text-xs text-muted-foreground" title={it.actor_label}>
                        {it.actor_label}
                      </td>
                      <td className="max-w-[10rem] truncate px-3 py-2 text-xs text-muted-foreground" title={it.agent_name ?? ""}>
                        {it.agent_name ?? "—"}
                      </td>
                      <td className="max-w-[18rem] truncate px-3 py-2 text-xs text-muted-foreground" title={it.last_message_preview ?? ""}>
                        {it.last_message_preview ?? <span className="italic">空</span>}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums text-xs">
                        {it.message_count}
                      </td>
                      <td className="px-3 py-2 text-right text-xs text-muted-foreground tabular-nums">
                        {formatTime(it.updated_at)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        {total > PAGE_SIZE && (
          <div className="flex items-center justify-between border-t border-border/40 pt-3">
            <Button
              variant="outline"
              size="sm"
              onClick={() => goPage(page - 2)}
              disabled={page <= 1}
            >
              <ChevronLeft className="h-3.5 w-3.5" />
              上一页
            </Button>
            <span className="text-xs text-muted-foreground tabular-nums">
              {offset + 1} – {Math.min(offset + PAGE_SIZE, total)} / {total}
            </span>
            <Button
              variant="outline"
              size="sm"
              onClick={() => goPage(page)}
              disabled={offset + PAGE_SIZE >= total}
            >
              下一页
              <ChevronRight className="h-3.5 w-3.5" />
            </Button>
          </div>
        )}
      </div>
    </ChatLogShell>
  );
}