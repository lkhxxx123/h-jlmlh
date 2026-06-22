"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { ChevronLeft } from "lucide-react";
import { adminApi } from "@/lib/api/admin";
import { ChatLogShell } from "../../_components/ChatLogSidebar";
import { MessageBubble } from "@/components/chat/MessageBubble";
import { ApiError } from "@/lib/api/client";
import { cn } from "@/lib/utils";
import type { ChatLogSource } from "@/lib/types/admin";

const SOURCE_LABEL: Record<ChatLogSource, string> = {
  login: "登录用户",
  public_share: "公开分享",
  widget_embed: "嵌入 Widget",
};
const VALID_SOURCES: ChatLogSource[] = ["login", "public_share", "widget_embed"];

function isValidSource(s: string): s is ChatLogSource {
  return (VALID_SOURCES as string[]).includes(s);
}

function formatTime(iso: string): string {
  const d = new Date(iso);
  const pad = (n: number) => n.toString().padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/**
 * Detail page for one chat-log row. Reads ``source`` + ``id`` from
 * the URL path so the route ``/admin/chat-log/{source}/{id}`` is
 * self-describing. Bad source values render a 404-style notice
 * instead of going through the API.
 */
export default function ChatLogDetailPage({
  params,
}: {
  params: { source: string; id: string };
}) {
  // Next 14: ``params`` is a plain object (the Promise shape only
  // landed in Next 15). Direct destructure, no React.use.
  const { source, id } = params;

  if (!isValidSource(source)) {
    return (
      <ChatLogShell activeKey="list">
        <div className="rounded-lg border border-dashed border-border/60 p-8 text-center text-sm text-muted-foreground">
          未知的来源类型 — <code className="text-xs">{source}</code>
          <div className="mt-3">
            <Link href="/admin/chat-log" className="inline-flex items-center gap-1 text-xs text-primary hover:underline">
              <ChevronLeft className="h-3 w-3" /> 返回列表
            </Link>
          </div>
        </div>
      </ChatLogShell>
    );
  }

  return <ChatLogDetailView source={source} id={id} />;
}

function ChatLogDetailView({ source, id }: { source: ChatLogSource; id: string }) {
  const query = useQuery({
    queryKey: ["admin", "chat-log", source, id],
    queryFn: () => adminApi.getChatLogConversation(source, id),
    retry: false,
  });

  if (query.isLoading) {
    return (
      <ChatLogShell activeKey="detail">
        <div className="rounded-lg border border-border/60 p-8 text-center text-sm text-muted-foreground">
          加载中…
        </div>
      </ChatLogShell>
    );
  }

  if (query.error) {
    const is404 = query.error instanceof ApiError && query.error.status === 404;
    return (
      <ChatLogShell activeKey="detail">
        <div className="rounded-lg border border-dashed border-border/60 p-8 text-center text-sm text-muted-foreground">
          {is404 ? "未找到该对话记录" : "加载失败 — 请稍后重试"}
          <div className="mt-3">
            <Link
              href="/admin/chat-log"
              className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
            >
              <ChevronLeft className="h-3 w-3" /> 返回列表
            </Link>
          </div>
        </div>
      </ChatLogShell>
    );
  }

  const data = query.data!;
  return (
    <ChatLogShell activeKey="detail">
      <div className="space-y-4">
        {/* Header */}
        <div>
          <Link
            href="/admin/chat-log"
            className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
          >
            <ChevronLeft className="h-3 w-3" /> 返回列表
          </Link>
          <div className="mt-2 flex items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <h1 className="truncate text-xl font-semibold" title={data.title}>{data.title}</h1>
              <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
                <span className={cn(
                  "inline-flex items-center rounded px-1.5 py-0.5 text-xs",
                  source === "login" && "bg-blue-500/10 text-blue-700 dark:text-blue-300",
                  source === "public_share" && "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
                  source === "widget_embed" && "bg-amber-500/10 text-amber-700 dark:text-amber-300",
                )}>
                  {SOURCE_LABEL[source]}
                </span>
                <span title={data.actor_label}>{data.actor_label}</span>
                {data.agent_name && (
                  <span>· Agent: <span className="text-foreground">{data.agent_name}</span></span>
                )}
                <span>· {data.messages.length} 条消息</span>
              </div>
            </div>
            <div className="shrink-0 text-right text-[11px] text-muted-foreground tabular-nums">
              <div>创建 {formatTime(data.created_at)}</div>
              <div>更新 {formatTime(data.updated_at)}</div>
            </div>
          </div>
        </div>

        {/* Message thread — reuses the chat page's MessageBubble so
            visual style matches what users see in /chat/{id}. The
            API returns the same shape, so we just narrow tool_calls
            and forward. */}
        <div className="overflow-hidden rounded-lg border border-border/60 bg-background">
          <div className="divide-y divide-border/30 px-4 py-2">
            {data.messages.length === 0 ? (
              <p className="py-6 text-center text-xs text-muted-foreground">（空对话）</p>
            ) : (
              data.messages.map((m) => (
                <div key={m.id} className="py-2">
                  <MessageBubble
                    msg={{
                      role: m.role,
                      content: m.content,
                      tokens_in: m.tokens_in,
                      tokens_out: m.tokens_out,
                    }}
                  />
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </ChatLogShell>
  );
}