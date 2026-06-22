"use client";
import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { ChatWindow } from "@/components/chat/ChatWindow";
import { conversationsApi } from "@/lib/api/conversations";
import { useChat } from "@/lib/hooks/useChat";
import { useQueryClient } from "@tanstack/react-query";
import type { Message } from "@jlmlh/shared-types";

export default function ChatPage() {
  const params = useParams<{ conversationId: string }>();
  const conversationId = params.conversationId;
  const qc = useQueryClient();
  const [initialLoad, setInitialLoad] = useState(true);

  const { messages, setMessages, streaming, streamingText, streamingToolCalls, ragPlan, ragSteps, streamingSteps, phase, phaseToolName, send, stop } = useChat({
    conversationId,
    onMessagePersisted: () => qc.invalidateQueries({ queryKey: ["conversations"] }),
  });

  useEffect(() => {
    setInitialLoad(true);
    setMessages([]);
    conversationsApi.messages(conversationId).then((msgs) => {
      setMessages(msgs);
      setInitialLoad(false);
    });
  }, [conversationId, setMessages]);

  if (initialLoad) {
    return <div className="flex h-full items-center justify-center text-muted-foreground">加载中…</div>;
  }

  return (
    <div className="h-full min-h-0">
      <ChatWindow
        messages={messages}
        streaming={streaming}
        streamingText={streamingText}
        streamingToolCalls={streamingToolCalls}
        ragPlan={ragPlan}
        ragSteps={ragSteps}
        streamingSteps={streamingSteps}
        phase={phase}
        phaseToolName={phaseToolName}
        onSend={send}
        onStop={stop}
      />
    </div>
  );
}
