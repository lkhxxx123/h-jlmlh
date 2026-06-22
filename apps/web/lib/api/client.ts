import { tokens } from "@/lib/auth/tokens";

const BASE = process.env.NEXT_PUBLIC_API_BASE || "/api/v1";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

interface FetchOpts extends RequestInit {
  auth?: boolean;
}

export async function apiFetch<T>(path: string, opts: FetchOpts = {}): Promise<T> {
  const { auth = true, headers, ...rest } = opts;
  const finalHeaders: Record<string, string> = {
    "Content-Type": "application/json",
    ...(headers as Record<string, string>),
  };
  if (auth && tokens.access) {
    finalHeaders.Authorization = `Bearer ${tokens.access}`;
  }
  const res = await fetch(`${BASE}${path}`, { ...rest, headers: finalHeaders });
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  const data = text ? JSON.parse(text) : undefined;
  if (!res.ok) {
    throw new ApiError(res.status, data?.detail || res.statusText);
  }
  return data as T;
}
