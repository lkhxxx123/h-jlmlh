"use client";
import { ChevronLeft, MessageCircle, MessageSquare, Settings, ShieldAlert } from "lucide-react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import { usePathname } from "next/navigation";
import { useRequireAuth } from "@/lib/auth/hooks";

interface Props {
  activeKey: "list" | "detail";
}

/**
 * Compact sidebar for the chat-log page. Two items: "返回管理后台"
 * (escapes back to /admin) and the chat-log itself (always active —
 *  we don't model sub-tabs inside chat-log yet).
 *
 *  Kept separate from AdminSidebar so the chat-log page doesn't need
 *  to fake a tab= state inside the configuration UI's URL scheme.
 */
export function ChatLogSidebar({ activeKey }: Props) {
  const pathname = usePathname();
  return (
    <aside className="hidden md:flex w-56 shrink-0 flex-col border-r border-border/60 bg-muted/20 overflow-y-auto">
      <div className="px-4 py-4">
        <h2 className="text-sm font-semibold">管理后台</h2>
        <p className="text-xs text-muted-foreground mt-0.5">对话记录</p>
      </div>
      <nav className="space-y-0.5 px-2 pb-4">
        <Link
          href="/admin?tab=agent"
          className="flex items-center gap-2 rounded-md px-2.5 py-1.5 text-sm text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
        >
          <ChevronLeft className="h-4 w-4 shrink-0" />
          <span className="truncate">返回配置</span>
        </Link>
        <Link
          href="/admin/chat-log"
          className={cn(
            "flex items-center gap-2 rounded-md px-2.5 py-1.5 text-sm transition-colors",
            activeKey === "list"
              ? "bg-primary/10 text-primary font-medium"
              : "text-muted-foreground hover:bg-muted hover:text-foreground",
          )}
        >
          <MessageSquare className="h-4 w-4 shrink-0" />
          <span className="truncate">对话列表</span>
        </Link>
        {/* Detail page — secondary nav entry inside the active list
            row, not a separate tab. Highlight only when the pathname
            matches a detail route. */}
        <div
          className={cn(
            "ml-3 mt-0.5 flex items-center gap-2 rounded-md px-2 py-1 text-xs transition-colors",
            activeKey === "detail"
              ? "text-primary font-medium"
              : "text-muted-foreground",
          )}
        >
          <MessageCircle className="h-3.5 w-3.5 shrink-0" />
          <span className="truncate">详情</span>
          {activeKey === "detail" && (
            <span className="ml-auto text-[10px] text-muted-foreground/70 truncate max-w-[6rem]">
              {pathname.split("/").pop()}
            </span>
          )}
        </div>
      </nav>
    </aside>
  );
}

/** Admin-required gate + sidebar shell. Used by both the chat-log
 *  list and detail pages so they share auth handling and the
 *  compact sidebar. */
export function ChatLogShell({
  children,
  activeKey,
}: {
  children: React.ReactNode;
  activeKey: "list" | "detail";
}) {
  // useRequireAuth returns { user, loading } and redirects to /login
  // when unauthenticated, so the early-return below only handles
  // loading + non-admin denial.
  const { user, loading } = useRequireAuth();
  if (loading) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground">
        加载中…
      </div>
    );
  }
  if (!user || !user.is_admin) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 text-center">
        <ShieldAlert className="h-8 w-8 text-muted-foreground/50" />
        <p className="text-sm text-muted-foreground">没有访问权限（需要 admin）</p>
        <Link
          href="/"
          className="inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 text-xs hover:bg-muted"
        >
          <ChevronLeft className="h-3 w-3" />
          返回对话
        </Link>
      </div>
    );
  }
  return (
    <div className="flex h-full">
      <ChatLogSidebar activeKey={activeKey} />
      <main className="flex-1 min-w-0 flex flex-col">
        <div className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-4xl p-6 pb-16">{children}</div>
        </div>
      </main>
    </div>
  );
}