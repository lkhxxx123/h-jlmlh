"use client";
import { useRequireAuth } from "@/lib/auth/hooks";
import { ConversationList } from "@/components/sidebar/ConversationList";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/context";
import { useRouter } from "next/navigation";
import { MobileSidebar } from "@/components/layout/MobileSidebar";
import { ThemeToggle } from "@/components/ThemeToggle";
import { LogOut, Sparkles } from "lucide-react";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { user, loading } = useRequireAuth();
  const { signOut } = useAuth();
  const router = useRouter();

  if (loading || !user) {
    return <main className="flex min-h-screen items-center justify-center text-muted-foreground">加载中…</main>;
  }

  return (
    <div className="flex h-screen">
      {/* Sidebar — hidden on mobile, drawer-style.
          aside is flex-col so ConversationList (flex-1) shares vertical space
          with the brand header and the pinned footer (shrink-0). */}
      <aside className="hidden w-72 shrink-0 flex-col border-r border-border/60 bg-background md:flex">
        {/* Brand header */}
        <div className="flex shrink-0 items-center gap-2 px-4 py-4">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <Sparkles className="h-4 w-4" />
          </div>
          <div className="leading-tight">
            <div className="text-sm font-semibold">Jlmlh</div>
            <div className="text-xs text-muted-foreground">Agent</div>
          </div>
        </div>

        <ConversationList isAdmin={user.is_admin} />

        {/* User + logout footer */}
        <div className="shrink-0 border-t border-border/40 p-2">
          <div className="flex items-center gap-2 rounded-md px-2 py-1.5">
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-medium uppercase">
              {user.email[0]}
            </div>
            <div className="min-w-0 flex-1 truncate text-xs text-muted-foreground">{user.email}</div>
            <ThemeToggle />
          </div>
          <Button
            variant="ghost"
            className="w-full justify-start text-muted-foreground hover:text-foreground"
            onClick={() => { signOut(); router.replace("/login"); }}
          >
            <LogOut className="h-4 w-4" />
            退出登录
          </Button>
        </div>
      </aside>

      {/* Main */}
      <div className="flex h-full flex-1 flex-col">
        <header className="flex items-center gap-2 border-b border-border/60 p-2 md:hidden">
          <MobileSidebar activeId={typeof window !== "undefined" ? window.location.pathname.split("/").pop() : undefined} />
          <div className="flex items-center gap-2">
            <div className="flex h-6 w-6 items-center justify-center rounded-md bg-primary text-primary-foreground">
              <Sparkles className="h-3.5 w-3.5" />
            </div>
            <span className="text-sm font-medium">Jlmlh</span>
          </div>
          <div className="ml-auto">
            <ThemeToggle />
          </div>
        </header>
        <div className="min-h-0 flex-1 overflow-hidden">{children}</div>
      </div>
    </div>
  );
}
