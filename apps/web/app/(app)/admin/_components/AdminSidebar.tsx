"use client";
import { BookOpen, ChevronRight, Cpu, Gauge, MessageCircle, MessageSquare, Settings, Sparkles, Server } from "lucide-react";
import { cn } from "@/lib/utils";
import type { Route } from "next";

export type AdminTab = "agent" | "llm" | "mcp" | "kb" | "widget" | "rate-limit" | "chat-log";
// Token 暂时不用（iframe 嵌入方案足够），保留在 type 里以后想恢复就改这一行。
// 子 tab 现在只剩 agent —— 折叠展开结构保留，避免改 page.tsx 的 props 类型。
export type WidgetSubTab = "agent" | "token";

/** Items that live inside the same ``/admin`` page (the tabbed
 *  configuration UI). Other sidebar items are external routes — the
 *  shell renders them as plain links that push a new URL. */
type SidebarItem =
  | { kind: "tab"; key: AdminTab; label: string; icon: React.ComponentType<{ className?: string }>; children?: { key: WidgetSubTab; label: string; icon: React.ComponentType<{ className?: string }> }[] }
  | { kind: "link"; key: "chat-log"; label: string; icon: React.ComponentType<{ className?: string }>; href: Route };

const NAV: SidebarItem[] = [
  { kind: "tab", key: "agent", label: "Agent 配置", icon: Settings },
  { kind: "tab", key: "llm", label: "LLM 源", icon: Cpu },
  { kind: "tab", key: "mcp", label: "MCP 服务器", icon: Server },
  { kind: "tab", key: "kb", label: "知识库", icon: BookOpen },
  // Widget tab：只显示 Widget Agent（token 路径已隐藏，将来要恢复就把下面注释打开）
  { kind: "tab", key: "widget", label: "Widget", icon: MessageCircle },
  //   children: [
  //     { key: "agent", label: "Widget Agent", icon: Sparkles },
  //     { key: "token", label: "Widget Token", icon: KeyRound },
  //   ],
  // },
  { kind: "tab", key: "rate-limit", label: "限流", icon: Gauge },
  // Chat log lives on its own route (``/admin/chat-log``) — separate
  // page so the list+detail flow doesn't get tangled into the tab
  // state of the configuration UI.
  { kind: "link", key: "chat-log", label: "对话记录", icon: MessageSquare, href: "/admin/chat-log" as Route },
];

/**
 * Decide if a sidebar item is the active one given the current URL.
 * Tabs match on the explicit ``tab=`` URL param (deep links survive
 * refresh); the chat-log link matches when the pathname is inside
 * its subtree.
 */
export function isActiveItem(
  item: SidebarItem,
  activeTab: AdminTab | null,
  pathname: string,
): boolean {
  if (item.kind === "tab") return activeTab === item.key;
  // item.kind === "link"
  return pathname.startsWith(item.href);
}

interface Props {
  /** Active internal tab key (when on the configuration page). Pass
   *  null when the URL is outside the tabbed UI. */
  activeTab: AdminTab | null;
  activeWidgetSub: WidgetSubTab;
  onTabChange: (tab: AdminTab) => void;
  onWidgetSubChange: (sub: WidgetSubTab) => void;
  /** Sidebar needs the current pathname to highlight the chat-log
   *  link when we're nested under ``/admin/chat-log/*``. */
  pathname: string;
}

/** Desktop sidebar nav. Renders top-level items; the Widget item
 *  expands to show Agent + Token when active. Chat-log renders as a
 *  plain link to ``/admin/chat-log`` (handled in the caller via
 *  ``router.push``). */
export function AdminSidebar({ activeTab, activeWidgetSub, onTabChange, onWidgetSubChange, pathname }: Props) {
  return (
    <aside className="hidden md:flex w-56 shrink-0 flex-col border-r border-border/60 bg-muted/20 overflow-y-auto">
      <div className="px-4 py-4">
        <h2 className="text-sm font-semibold">管理后台</h2>
        <p className="text-xs text-muted-foreground mt-0.5">配置 agent 行为</p>
      </div>
      <nav className="space-y-0.5 px-2 pb-4">
        {NAV.map((item) => {
          const Icon = item.icon;
          const isActive = isActiveItem(item, activeTab, pathname);
          if (item.kind === "link") {
            return (
              <a
                key={item.key}
                href={item.href}
                className={cn(
                  "w-full flex items-center gap-2 rounded-md px-2.5 py-1.5 text-sm transition-colors",
                  isActive
                    ? "bg-primary/10 text-primary font-medium"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground",
                )}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span className="truncate">{item.label}</span>
              </a>
            );
          }
          return (
            <div key={item.key}>
              <button
                onClick={() => onTabChange(item.key)}
                className={cn(
                  "w-full flex items-center gap-2 rounded-md px-2.5 py-1.5 text-sm transition-colors",
                  isActive
                    ? "bg-primary/10 text-primary font-medium"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground",
                )}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span className="truncate">{item.label}</span>
                {item.children && (
                  <ChevronRight
                    className={cn(
                      "ml-auto h-3.5 w-3.5 transition-transform",
                      isActive && "rotate-90",
                    )}
                  />
                )}
              </button>
              {item.children && isActive && (
                <div className="ml-3 mt-0.5 space-y-0.5 border-l border-border/60 pl-3">
                  {item.children.map((sub) => {
                    const SubIcon = sub.icon;
                    const isSubActive = activeWidgetSub === sub.key;
                    return (
                      <button
                        key={sub.key}
                        onClick={() => onWidgetSubChange(sub.key)}
                        className={cn(
                          "w-full flex items-center gap-2 rounded-md px-2 py-1 text-xs transition-colors",
                          isSubActive
                            ? "text-primary font-medium"
                            : "text-muted-foreground hover:text-foreground",
                        )}
                      >
                        <SubIcon className="h-3.5 w-3.5 shrink-0" />
                        <span className="truncate">{sub.label}</span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}
      </nav>
    </aside>
  );
}

/** Mobile horizontal tab bar. Widget shows a second row of sub-tabs
 *  when active. */
export function AdminMobileTabs({
  activeTab,
  activeWidgetSub,
  onTabChange,
  onWidgetSubChange,
}: Props) {
  return (
    <div className="md:hidden border-b border-border/60 bg-muted/20">
      <div className="overflow-x-auto">
        <div className="flex">
          {NAV.map((item) => {
            if (item.kind === "link") {
              return (
                <a
                  key={item.key}
                  href={item.href}
                  className={cn(
                    "px-3 py-2 text-sm whitespace-nowrap border-b-2 transition-colors shrink-0",
                    "border-transparent text-muted-foreground",
                  )}
                >
                  {item.label}
                </a>
              );
            }
            const isActive = activeTab === item.key;
            return (
              <button
                key={item.key}
                onClick={() => onTabChange(item.key)}
                className={cn(
                  "px-3 py-2 text-sm whitespace-nowrap border-b-2 transition-colors shrink-0",
                  isActive
                    ? "border-primary text-primary font-medium"
                    : "border-transparent text-muted-foreground",
                )}
              >
                {item.label}
              </button>
            );
          })}
        </div>
      </div>
      {activeTab === "widget" && (
        <div className="flex overflow-x-auto border-t border-border/40 bg-muted/10">
          {/* Widget sub-tabs collapsed in NAV right now; re-add the
              children mapping here when the parent item regains
              them. */}
        </div>
      )}
    </div>
  );
}