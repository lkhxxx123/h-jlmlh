// Widget-side API client. Same SSE parser as apps/web/lib/api/chat.ts
// but with the X-Widget-Token / X-Visitor-Id headers instead of Bearer
// JWT. POST /widget/{token}/sessions returns-or-creates the visitor's
// default session — that's all the widget needs to bootstrap.

import type { SSEEvent, SendMessageRequest } from "./types";
import type { WidgetSession, WidgetMessage } from "./types";

export interface ClientOpts {
  apiBase: string;
  token: string;
  visitorId: string;
}

export class WidgetClient {
  private apiBase: string;
  private token: string;
  private visitorId: string;

  constructor(opts: ClientOpts) {
    this.apiBase = opts.apiBase.replace(/\/+$/, "");
    this.token = opts.token;
    this.visitorId = opts.visitorId;
  }

  private headers(): Record<string, string> {
    return {
      "Content-Type": "application/json",
      "X-Widget-Token": this.token,
      "X-Visitor-Id": this.visitorId,
    };
  }

  private url(path: string): string {
    return `${this.apiBase}/widget/${this.token}${path}`;
  }

  /** Return-or-create the default session for (token, visitor). */
  async getOrCreateDefaultSession(): Promise<WidgetSession> {
    const res = await fetch(this.url("/sessions"), {
      method: "POST",
      headers: this.headers(),
      body: "{}",
    });
    if (!res.ok) {
      throw new Error(`session bootstrap failed: ${res.status} ${await res.text()}`);
    }
    return res.json();
  }

  /** Create a new non-default session (for "new chat" button). */
  async createNewSession(title?: string): Promise<WidgetSession> {
    const res = await fetch(this.url("/sessions/new"), {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({ title: title ?? null }),
    });
    if (!res.ok) {
      throw new Error(`create session failed: ${res.status}`);
    }
    return res.json();
  }

  /** List past messages for a session. */
  async listMessages(sessionId: string): Promise<WidgetMessage[]> {
    const res = await fetch(this.url(`/sessions/${sessionId}/messages`), {
      method: "GET",
      headers: this.headers(),
    });
    if (!res.ok) {
      throw new Error(`list messages failed: ${res.status}`);
    }
    return res.json();
  }

  /**
   * Stream an assistant reply. Returns immediately; consumer subscribes
   * via the `onEvent` callback. SSE format mirrors the auth'd endpoint —
   * see apps/web/lib/api/chat.ts for the parser counterpart.
   */
  async streamMessage(
    sessionId: string,
    body: SendMessageRequest,
    onEvent: (e: SSEEvent) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    const res = await fetch(this.url(`/sessions/${sessionId}/messages`), {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify(body),
      signal,
    });
    if (!res.ok || !res.body) {
      const errText = await res.text().catch(() => "");
      throw new Error(`stream failed: ${res.status} ${errText}`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      // sse_starlette emits CRLF; normalize so the \n\n split below
      // catches every event separator regardless of line ending.
      const normalized = buffer.replace(/\r\n/g, "\n");
      const parts = normalized.split("\n\n");
      buffer = parts.pop() ?? "";
      for (const part of parts) {
        const ev = parseSSEBlock(part);
        if (ev) onEvent(ev);
      }
    }
  }
}

function parseSSEBlock(block: string): SSEEvent | null {
  const dataLines: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
  }
  if (dataLines.length === 0) return null;
  try {
    return JSON.parse(dataLines.join("\n")) as SSEEvent;
  } catch {
    return null;
  }
}