// Visitor identity. localStorage-backed UUID v4 that survives reloads
// but resets across incognito sessions — which matches the "one
// visitor per browser profile" semantic the API enforces.

const KEY = "chw_vid";

function uuid4(): string {
  // crypto.randomUUID is available everywhere modern enough to embed
  // a chat widget. Fall back to a manual v4 only if it's missing.
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  const bytes = new Uint8Array(16);
  (crypto ?? (globalThis as any).msCrypto).getRandomValues(bytes);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0"));
  return `${hex.slice(0, 4).join("")}-${hex.slice(4, 6).join("")}-${hex.slice(6, 8).join("")}-${hex.slice(8, 10).join("")}-${hex.slice(10, 16).join("")}`;
}

export function getVisitorId(): string {
  try {
    const existing = localStorage.getItem(KEY);
    if (existing) return existing;
    const fresh = uuid4();
    localStorage.setItem(KEY, fresh);
    return fresh;
  } catch {
    // localStorage blocked (private mode / sandboxed iframe).
    // Fall back to in-memory id; visitor will look like a new visitor
    // on every reload, which is acceptable — embed is best-effort.
    return uuid4();
  }
}