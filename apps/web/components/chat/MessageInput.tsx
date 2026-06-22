"use client";
import { useState } from "react";
import { ArrowUp, StopCircle } from "lucide-react";
import { Button } from "@/components/ui/button";

interface Props {
  onSend: (text: string) => void;
  /** When streaming, the send button is replaced with a stop button. */
  streaming?: boolean;
  onStop?: () => void;
}

export function MessageInput({ onSend, streaming, onStop }: Props) {
  const [text, setText] = useState("");
  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!text.trim() || streaming) return;
    onSend(text);
    setText("");
  }
  // `streaming` greys the textarea so the user can see the in-flight turn
  // is owned by the LLM, and the trailing action swaps to Stop.
  return (
    // Rounded container that holds the input + send button as one unit.
    // Subtle border + focus-within ring keeps the whole field cohesive
    // rather than two separate widgets fighting each other.
    <form
      onSubmit={submit}
      className="flex items-end gap-2 rounded-3xl border bg-background p-2 pl-4 transition-colors focus-within:border-primary/50 focus-within:ring-2 focus-within:ring-primary/20"
    >
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          // Enter to send, Shift+Enter for newline. Matches ChatGPT.
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            submit(e);
          }
        }}
        rows={1}
        placeholder={streaming ? "生成中…  (Shift+Enter 换行)" : "发送消息…  (Shift+Enter 换行)"}
        disabled={streaming}
        className="max-h-40 min-h-[1.5rem] flex-1 resize-none bg-transparent py-1.5 text-sm placeholder:text-muted-foreground focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50"
      />
      {streaming ? (
        <Button
          type="button"
          size="icon"
          onClick={onStop}
          className="h-8 w-8 shrink-0 rounded-full"
          aria-label="停止生成"
        >
          <StopCircle className="h-4 w-4" />
        </Button>
      ) : (
        <Button
          type="submit"
          size="icon"
          disabled={!text.trim()}
          className="h-8 w-8 shrink-0 rounded-full"
          aria-label="发送"
        >
          <ArrowUp className="h-4 w-4" />
        </Button>
      )}
    </form>
  );
}
