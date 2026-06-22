"use client";
import { useState } from "react";
import { Menu } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetTrigger } from "@/components/ui/sheet";
import { ConversationList } from "@/components/sidebar/ConversationList";
import { useAuth } from "@/lib/auth/context";

export function MobileSidebar({ activeId }: { activeId?: string }) {
  const [open, setOpen] = useState(false);
  const { user } = useAuth();
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button variant="ghost" size="icon" className="md:hidden">
          <Menu className="h-5 w-5" />
        </Button>
      </SheetTrigger>
      <SheetContent side="left" className="w-72 p-0">
        <ConversationList activeId={activeId} isAdmin={user?.is_admin ?? false} />
      </SheetContent>
    </Sheet>
  );
}
