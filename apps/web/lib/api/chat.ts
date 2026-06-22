import { tokens } from "@/lib/auth/tokens";
import type { SSEEvent, SendMessageRequest } from "@jlmlh/shared-types";

const BASE = process.env.NEXT_PUBLIC_API_BASE || "/api/v1";

export async function streamChat(
  conversationId: string,
  body: SendMessageRequest,
  onEvent: (e: SSEEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(
    `${BASE}/conversations/${conversationId}/messages`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(tokens.access ? { Authorization: `Bearer ${tokens.access}` } : {}),
      },
      body: JSON.stringify(body),
      signal,
    },
  );
  if (!res.ok || !res.body) {
    throw new Error(`chat failed: ${res.status}`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    // sse_starlette emits CRLF line endings (\r\n); the SSE spec allows either
    // CRLF or LF. Normalize to LF so the \n\n split below catches every event
    // separator regardless of which line ending the server used.
    const normalized = buffer.replace(/\r\n/g, "\n");
    const parts = normalized.split("\n\n");
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      const ev = parseSSEBlock(part);
      if (ev) onEvent(ev);
    }
  }
}

function parseSSEBlock(block: string): SSEEvent | null {
  let event = "message";
  const dataLines: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
  }
  if (dataLines.length === 0) return null;
  try {
    return JSON.parse(dataLines.join("\n")) as SSEEvent;
  } catch {
    return null;
  }
}
