import { memo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeHighlight from "rehype-highlight";
import { Coins, Sparkles } from "lucide-react";
import { cn } from "@/lib/utils";
import type { Message } from "@jlmlh/shared-types";

interface Props {
  msg: Pick<Message, "role" | "content" | "tokens_in" | "tokens_out">;
  /**
   * When true, the bubble is in the middle of streaming and we use a cheap
   * render path (plain text, no markdown parsing). ReactMarkdown + remarkGfm
   * + rehypeHighlight would otherwise re-parse the entire string and re-run
   * syntax highlighting on every code block for every token — easily 10-50ms
   * per delta, which blocks the main thread and looks stuttery.
   *
   * Once streaming completes, the persisted bubble re-renders without `live`
   * and gets the full markdown treatment in one shot.
   */
  live?: boolean;
}

export const MessageBubble = memo(function MessageBubble({ msg, live }: Props) {
  const isUser = msg.role === "user";

  if (isUser) {
    // User message: subtle muted bubble on the right. ChatGPT-style — no
    // solid color, just a quiet gray bubble that doesn't compete with the
    // AI's response.
    return (
      <div className="flex justify-end">
        <div className="max-w-[75%] whitespace-pre-wrap rounded-3xl bg-muted px-4 py-2.5 text-sm leading-relaxed">
          {msg.content}
        </div>
      </div>
    );
  }

  // AI message: no bubble at all. Violet avatar on the left, content as
  // plain prose on the right. This is the ChatGPT / Claude.ai pattern —
  // makes the AI's response feel like content rather than a chat message.
  return (
    <div className="flex gap-3">
      <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground">
        <Sparkles className="h-3.5 w-3.5" />
      </div>
      <div className={cn("min-w-0 flex-1 space-y-2 pt-0.5 text-sm leading-relaxed")}>
        {/* Tool calls used to render here as inline pills, but the
            StepTimeline (mounted above the bubble while streaming, and
            visible in the message row after streaming) already shows
            which tools ran during this turn. Re-stating the same list
            inside the bubble just clutters the answer — the jlmlh
            step card is the single source of truth for tool activity. */}
        {live ? (
          // Plain text during streaming — cheap, no parse cost.
          // whitespace-pre-wrap preserves newlines the model emits mid-stream.
          <p className="whitespace-pre-wrap">{msg.content}</p>
        ) : (
          // Full markdown after streaming completes. Inline styles here
          // because @tailwindcss/typography (.prose) isn't installed;
          // keeping it minimal lets the new design tokens drive the look.
          <div className="space-y-3 [&_p]:leading-relaxed [&_pre]:overflow-x-auto [&_pre]:rounded-lg [&_pre]:bg-muted [&_pre]:p-3 [&_pre]:text-xs [&_code]:rounded [&_code]:bg-muted [&_code]:px-1 [&_code]:py-0.5 [&_code]:text-xs [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5 [&_h1]:text-base [&_h1]:font-semibold [&_h2]:text-base [&_h2]:font-semibold [&_h3]:text-sm [&_h3]:font-semibold [&_a]:text-primary [&_a]:underline [&_blockquote]:border-l-2 [&_blockquote]:border-border [&_blockquote]:pl-3 [&_blockquote]:text-muted-foreground">
            <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeHighlight]}>
              {msg.content}
            </ReactMarkdown>
          </div>
        )}
        {/* Token usage footer. Only render on the persisted bubble (not
            during streaming) so the count doesn't pop in mid-typewriter
            and we don't re-render Markdown on every usage update. */}
        {!live && (msg.tokens_in || msg.tokens_out) ? (
          <div className="flex items-center gap-1 pt-1 text-[11px] text-muted-foreground/70">
            <Coins className="h-3 w-3" />
            <span>
              {msg.tokens_in ?? 0}↑ · {msg.tokens_out ?? 0}↓ tokens
            </span>
          </div>
        ) : null}
      </div>
    </div>
  );
});
