"use client";
/** Rate-limit settings — singleton row, admin-editable at runtime.

Two-tier UI:

1. **Master switch** — the ``enabled`` toggle is the emergency kill
   switch for the whole limiter pipeline. Flip it off to let every
   chat request through unmetered (the env ``RATE_LIMIT_ENABLED`` is
   the *deployment-time* kill switch; this toggle is the runtime one).

2. **Per-identity caps** — four fixed-window hourly limits, applied
   in pairs (identity bucket + per-IP safety net) on every LLM
   request. The form is a plain ``PUT`` partial update — the service
   PATCHes only the fields the operator actually changes, so leaving
   the inputs untouched and clicking save is a no-op (only ``updated_at``
   and ``updated_by`` advance).

Each cap has a short hint under the input explaining which endpoint
the bucket protects. The "source" badge in the meta footer tells the
operator whether they're looking at the seeded env defaults
(``source="env"``) or an admin-edited row (``source="db"``).
*/
import { useState, useEffect } from "react";
import { AlertTriangle, CheckCircle2, Gauge, Save } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { RateLimitConfig, RateLimitConfigUpdate } from "@/lib/types/admin";

interface Props {
  config: RateLimitConfig;
  onSave: (body: RateLimitConfigUpdate) => Promise<void>;
  /** The current admin user's id — used to label the next "updated_by".
   *  Not strictly needed for display, but handy for sanity-checking that
   *  the saved row's updated_by matches the operator on screen. */
  currentUserId: string;
}

interface CapField {
  key: keyof Pick<RateLimitConfigUpdate, "per_user_per_hour" | "per_visitor_per_hour" | "per_widget_token_per_hour" | "per_ip_per_hour">;
  label: string;
  hint: string;
  /** Sensible default shown when the field is blank (avoids "0" if the
   *  user clears the input by accident before saving). */
  fallback: number;
}

const CAPS: CapField[] = [
  {
    key: "per_user_per_hour",
    label: "登录用户",
    hint: "对 /conversations/{id}/messages 的 per-user 桶。普通用户每 60/h 约 1 msg/min。",
    fallback: 60,
  },
  {
    key: "per_visitor_per_hour",
    label: "公开链接访客",
    hint: "对 /public/chat/{slug}/sessions/{sid}/messages 的 per-visitor 桶（按 X-Visitor-Id）。",
    fallback: 60,
  },
  {
    key: "per_ip_per_hour",
    label: "每 IP（兜底）",
    hint: "per-IP 安全网。办公室 NAT 多人共享 IP 时需要留余量；过低会误伤。",
    fallback: 120,
  },
];

export function RateLimitSettings({ config, onSave, currentUserId }: Props) {
  const [enabled, setEnabled] = useState(config.enabled);
  const [caps, setCaps] = useState({
    per_user_per_hour: String(config.per_user_per_hour),
    per_visitor_per_hour: String(config.per_visitor_per_hour),
    per_widget_token_per_hour: String(config.per_widget_token_per_hour),
    per_ip_per_hour: String(config.per_ip_per_hour),
  });
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState<string | null>(null);

  // Re-sync local form state when the parent query refetches (e.g. after
  // a successful save invalidates the cache). This is what keeps the
  // displayed "updated_at" honest.
  useEffect(() => {
    setEnabled(config.enabled);
    setCaps({
      per_user_per_hour: String(config.per_user_per_hour),
      per_visitor_per_hour: String(config.per_visitor_per_hour),
      per_widget_token_per_hour: String(config.per_widget_token_per_hour),
      per_ip_per_hour: String(config.per_ip_per_hour),
    });
  }, [config]);

  function parseCap(key: keyof typeof caps, fallback: number): number {
    const raw = caps[key].trim();
    if (!raw) return fallback;
    const n = Number(raw);
    // Server enforces >= 1; we mirror that client-side to fail fast
    // before the PUT round-trip. NaN also falls through to the fallback.
    return Number.isFinite(n) && n >= 1 ? Math.floor(n) : fallback;
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      // Build the partial-update payload. Only include fields that
      // actually changed — the service treats None as "leave alone".
      const body: RateLimitConfigUpdate = {};
      if (enabled !== config.enabled) body.enabled = enabled;
      const parsed: Record<string, number> = {};
      for (const c of CAPS) parsed[c.key] = parseCap(c.key, c.fallback);
      if (parsed.per_user_per_hour !== config.per_user_per_hour) {
        body.per_user_per_hour = parsed.per_user_per_hour;
      }
      if (parsed.per_visitor_per_hour !== config.per_visitor_per_hour) {
        body.per_visitor_per_hour = parsed.per_visitor_per_hour;
      }
      if (parsed.per_widget_token_per_hour !== config.per_widget_token_per_hour) {
        body.per_widget_token_per_hour = parsed.per_widget_token_per_hour;
      }
      if (parsed.per_ip_per_hour !== config.per_ip_per_hour) {
        body.per_ip_per_hour = parsed.per_ip_per_hour;
      }
      if (Object.keys(body).length === 0) {
        // Nothing changed — surface this so the operator isn't left
        // wondering whether the save went through.
        setError("没有改动");
        return;
      }
      await onSave(body);
      setSavedAt(new Date().toISOString());
    } catch (e) {
      setError(e instanceof Error ? e.message : "保存失败");
    } finally {
      setSubmitting(false);
    }
  }

  const dirty =
    enabled !== config.enabled ||
    CAPS.some((c) => parseCap(c.key, c.fallback) !== config[c.key]);

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      {/* ---- master switch ---- */}
      <section className="rounded-lg border border-border/60 bg-card p-5 space-y-3">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Gauge className="h-4 w-4 text-muted-foreground" />
            <h2 className="text-sm font-medium">总开关</h2>
          </div>
          <label className="inline-flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
              className="h-4 w-4 rounded border-border accent-primary cursor-pointer"
            />
            <span className={enabled ? "" : "text-muted-foreground"}>
              启用限流
            </span>
          </label>
        </div>
        {!enabled && (
          <div className="flex items-start gap-2 rounded-md border border-amber-500/30 bg-amber-500/5 p-3 text-xs text-amber-700 dark:text-amber-400">
            <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
            <span>
              关闭后所有 chat / public / widget 请求都不再检查限流桶。请仅在排查问题时关闭。
            </span>
          </div>
        )}
      </section>

      {/* ---- per-identity caps ---- */}
      <section className="rounded-lg border border-border/60 bg-card p-5 space-y-4">
        <div>
          <h2 className="text-sm font-medium">每小时上限</h2>
          <p className="mt-1 text-xs text-muted-foreground">
            每个 LLM 端点叠加两层桶：身份桶（紧）+ 每 IP 兜底（松）。改动即时生效。
          </p>
        </div>
        <div className="grid gap-4 md:grid-cols-2">
          {CAPS.map((c) => (
            <div key={c.key} className="space-y-1.5">
              <Label htmlFor={c.key}>{c.label}</Label>
              <div className="flex items-center gap-2">
                <Input
                  id={c.key}
                  type="number"
                  inputMode="numeric"
                  min={1}
                  step={1}
                  value={caps[c.key]}
                  onChange={(e) =>
                    setCaps((prev) => ({ ...prev, [c.key]: e.target.value }))
                  }
                  className="w-32"
                />
                <span className="text-xs text-muted-foreground">次 / 小时</span>
              </div>
              <p className="text-xs text-muted-foreground">{c.hint}</p>
            </div>
          ))}
        </div>
      </section>

      {/* ---- meta + save ---- */}
      <section className="rounded-lg border border-border/60 bg-muted/20 p-4 flex flex-wrap items-center gap-x-6 gap-y-2 text-xs text-muted-foreground">
        <span>
          数据源：
          <span className="ml-1 inline-flex items-center rounded bg-background border border-border/60 px-1.5 py-0.5 font-mono text-[11px]">
            {config.source}
          </span>
        </span>
        <span>
          上次更新：{new Date(config.updated_at).toLocaleString("zh-CN")}
        </span>
        <span>
          更新人：
          <span className="ml-1 font-mono text-[11px]">
            {config.updated_by ?? "—"}
          </span>
        </span>
        {savedAt && (
          <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400">
            <CheckCircle2 className="h-3 w-3" />
            已保存
          </span>
        )}
      </section>

      {error && (
        <div className="rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          {error}
        </div>
      )}

      <div className="flex justify-end gap-2">
        <Button
          type="submit"
          disabled={!dirty || submitting}
          size="sm"
        >
          <Save className="h-3.5 w-3.5" />
          {submitting ? "保存中…" : "保存"}
        </Button>
      </div>
    </form>
  );
}