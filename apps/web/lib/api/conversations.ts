import { apiFetch } from "./client";
import type { Conversation, Message, ConversationCreate } from "@jlmlh/shared-types";

export const conversationsApi = {
  list: () => apiFetch<Conversation[]>("/conversations"),
  create: (body: ConversationCreate) =>
    apiFetch<Conversation>("/conversations", { method: "POST", body: JSON.stringify(body) }),
  get: (id: string) => apiFetch<Conversation>(`/conversations/${id}`),
  update: (
    id: string,
    body: { title?: string; model?: string | null; system_prompt?: string | null },
  ) =>
    apiFetch<Conversation>(`/conversations/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  delete: (id: string) =>
    apiFetch<void>(`/conversations/${id}`, { method: "DELETE" }),
  messages: (id: string) =>
    apiFetch<Message[]>(`/conversations/${id}/messages`),
};
