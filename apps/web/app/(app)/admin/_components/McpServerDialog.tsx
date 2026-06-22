"use client";
import { useState, useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { Plus, X, Wrench, Info, Plug, Loader2, CheckCircle2, AlertCircle } from "lucide-react";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";
import { adminApi } from "@/lib/api/admin";
import type {
  McpServer, McpServerCreate, McpServerEnvVar, McpServerTestResult,
} from "@/lib/types/admin";

type Mode = "create" | "edit";
type TransportT = "stdio" | "sse" | "http" | "streamable_http";

interface Props {
  mode: Mode;
  initial: McpServer | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSubmit: (data: McpServerCreate) => Promise<void>;
}

const TRANSPORTS: TransportT[] = ["stdio", "sse", "http", "streamable_http"];

// Hover hints shown for each transport option. Keep the first line short
// (browser tooltip truncates on small screens); details go on a 2nd line.
const TRANSPORT_HINTS: Record<TransportT, string> = {
  stdio: "启动一个本地子进程作为 MCP 服务。需要本机装有可执行文件（如 python、npx）。\n适合：自己写的 MCP server、npx 包。",
  sse: "连到远程 MCP 服务的 Server-Sent Events 端点（GET /sse，旧版 MCP 协议）。\n适合：返回 text/event-stream 的服务。",
  http: "连到远程 MCP 服务的 HTTP 端点（短连接请求/响应）。\n适合：返回 application/json 的服务。",
  streamable_http: "连到远程 MCP 服务的 Streamable HTTP 端点（POST 双向 JSON-RPC，新版 MCP 2025-03-26 协议）。\n适合：大多数云端 MCP（天眼查等），URL 通常是 /v1 或 /mcp。",
};

export function McpServerDialog({ mode, initial, open, onOpenChange, onSubmit }: Props) {
  // Form state
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [transport, setTransport] = useState<"stdio" | "sse" | "http" | "streamable_http">("stdio");
  const [command, setCommand] = useState("");
  const [argsText, setArgsText] = useState("");  // raw textarea, parsed on submit
  const [url, setUrl] = useState("");
  const [headersText, setHeadersText] = useState("");  // raw JSON
  const [env, setEnv] = useState<McpServerEnvVar[]>([]);
  const [enabled, setEnabled] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Test-connection state. Result is shown above the footer as a banner
  // so the user can see if their config is valid BEFORE saving.
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<McpServerTestResult | null>(null);

  // Transport hint tooltip — portal-rendered so it escapes the dialog's
  // overflow-y-auto. Without the portal the first transport's hint gets
  // clipped by the dialog's top edge when it pops above the button.
  const [hoverT, setHoverT] = useState<TransportT | null>(null);
  const [hoverAnchor, setHoverAnchor] = useState<{ left: number; top: number } | null>(null);
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);

  // Reset form when dialog opens
  useEffect(() => {
    if (!open) return;
    if (mode === "edit" && initial) {
      setName(initial.name);
      setDescription(initial.description ?? "");
      setTransport(initial.transport);
      setCommand(initial.command ?? "");
      setArgsText((initial.args ?? []).join(" "));
      setUrl(initial.url ?? "");
      setHeadersText(initial.headers ? JSON.stringify(initial.headers, null, 2) : "");
      // Server only returns env_names (no values) for security. On edit we
      // leave value fields blank — re-entering them is the only way to
      // update them; leaving them blank keeps the existing encrypted value.
      setEnv((initial.env_names ?? []).map((n) => ({ name: n, value: "" })));
      setEnabled(initial.enabled);
    } else {
      setName("");
      setDescription("");
      setTransport("stdio");
      setCommand("");
      setArgsText("");
      setUrl("");
      setHeadersText("");
      setEnv([]);
      setEnabled(true);
    }
    setError(null);
  }, [open, mode, initial]);

  // Clear stale test result when the user changes any field. Otherwise the
  // banner lies — "ok=true" is true only for the config that was probed.
  useEffect(() => {
    setTestResult(null);
  }, [name, description, transport, command, argsText, url, headersText, env, enabled]);

  // Parses the same way handleSubmit does. Used by both submit and the
  // test-connection probe so the user gets consistent validation.
  function buildPayload(): McpServerCreate | string {
    if (!name.trim()) return "名称必填";
    if (transport === "stdio" && !command.trim()) return "stdio 传输需要 command";
    if ((transport === "sse" || transport === "http" || transport === "streamable_http") && !url.trim()) {
      return `${transport.toUpperCase()} 传输需要 URL`;
    }
    let args: string[] | null = null;
    const trimmedArgs = argsText.trim();
    if (trimmedArgs) {
      if (trimmedArgs.startsWith("[")) {
        try {
          const parsed = JSON.parse(trimmedArgs);
          if (!Array.isArray(parsed)) return "args 必须是 JSON 数组";
          args = parsed.map(String);
        } catch {
          return "args JSON 解析失败";
        }
      } else {
        args = trimmedArgs.split(/\s+/).filter(Boolean);
      }
    }
    let headers: Record<string, string> | null = null;
    const trimmedHeaders = headersText.trim();
    if (trimmedHeaders) {
      try {
        const parsed = JSON.parse(trimmedHeaders);
        if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
          return "headers 必须是 JSON 对象";
        }
        headers = Object.fromEntries(Object.entries(parsed).map(([k, v]) => [k, String(v)]));
      } catch {
        return "headers JSON 解析失败";
      }
    }
    const cleanEnv = env.filter((e) => e.name.trim());
    return {
      name: name.trim(),
      description: description.trim() || null,
      transport,
      command: transport === "stdio" ? command.trim() : null,
      args,
      env: cleanEnv.length > 0 ? cleanEnv : null,
      url: transport !== "stdio" ? url.trim() || null : null,
      headers,
      enabled,
    };
  }

  async function handleTest() {
    setError(null);
    setTestResult(null);
    const payload = buildPayload();
    if (typeof payload === "string") {
      setError(payload);
      return;
    }
    setTesting(true);
    try {
      const result = mode === "edit" && initial
        ? await adminApi.testMcpServer(initial.id)
        : await adminApi.testMcpConfig(payload);
      setTestResult(result);
    } catch (e) {
      setTestResult({
        ok: false, tool_count: 0, tool_names: [],
        latency_ms: 0, error: (e as Error).message || "测试失败",
      });
    } finally {
      setTesting(false);
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    const payload = buildPayload();
    if (typeof payload === "string") {
      setError(payload);
      return;
    }
    try {
      setSubmitting(true);
      await onSubmit(payload);
      onOpenChange(false);
    } catch (e) {
      setError((e as Error).message || "提交失败");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Wrench className="h-4 w-4" />
            {mode === "create" ? "新建 MCP Server" : `编辑 ${initial?.name ?? ""}`}
          </DialogTitle>
          <DialogDescription>
            配置一个 MCP 工具源。stdio 模式会启动子进程，sse/http/streamable_http 模式连远程端点。
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          {/* Name + enabled */}
          <div className="grid grid-cols-[1fr_auto] gap-3 items-end">
            <div className="space-y-1.5">
              <Label htmlFor="mcp-name">名称</Label>
              <Input
                id="mcp-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="weather"
                required
              />
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
                className="h-4 w-4 rounded border-border"
              />
              启用
            </label>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="mcp-desc">描述</Label>
            <Input
              id="mcp-desc"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Open-Meteo weather lookup"
            />
          </div>

          {/* Transport */}
          <div className="space-y-1.5">
            <Label>传输方式</Label>
            <div className="flex flex-wrap gap-2">
              {TRANSPORTS.map((t) => {
                const onShow = (e: React.MouseEvent<HTMLButtonElement> | React.FocusEvent<HTMLButtonElement>) => {
                  const r = e.currentTarget.getBoundingClientRect();
                  setHoverAnchor({ left: r.left + r.width / 2, top: r.top });
                  setHoverT(t);
                };
                const onHide = () => setHoverT((cur) => (cur === t ? null : cur));
                return (
                  <button
                    key={t}
                    type="button"
                    onClick={() => setTransport(t)}
                    onMouseEnter={onShow}
                    onMouseLeave={onHide}
                    onFocus={onShow}
                    onBlur={onHide}
                    aria-describedby={`mcp-transport-hint-${t}`}
                    className={cn(
                      "flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-sm transition-colors",
                      transport === t
                        ? "border-primary bg-primary/10 text-foreground"
                        : "border-border/60 text-muted-foreground hover:border-border",
                    )}
                  >
                    <span>{t}</span>
                    <Info
                      aria-hidden
                      className="h-3.5 w-3.5 text-muted-foreground/70"
                    />
                  </button>
                );
              })}
            </div>
          </div>

          {/* Conditional fields */}
          {transport === "stdio" && (
            <>
              <div className="space-y-1.5">
                <Label htmlFor="mcp-cmd">Command</Label>
                <Input
                  id="mcp-cmd"
                  value={command}
                  onChange={(e) => setCommand(e.target.value)}
                  placeholder="python"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="mcp-args">Args（空格分隔，或 JSON 数组）</Label>
                <Input
                  id="mcp-args"
                  value={argsText}
                  onChange={(e) => setArgsText(e.target.value)}
                  placeholder='-m app.mcp.weather_server'
                />
              </div>
              <div className="space-y-1.5">
                <Label className="flex items-center gap-2">
                  环境变量
                  <span className="text-xs text-muted-foreground">（保存时加密）</span>
                </Label>
                <div className="space-y-2">
                  {env.map((row, idx) => (
                    <div key={idx} className="flex gap-2">
                      <Input
                        value={row.name}
                        onChange={(e) => {
                          const next = [...env];
                          next[idx] = { ...row, name: e.target.value };
                          setEnv(next);
                        }}
                        placeholder="LOG_LEVEL"
                        className="flex-1"
                      />
                      <Input
                        type="password"
                        value={row.value}
                        onChange={(e) => {
                          const next = [...env];
                          next[idx] = { ...row, value: e.target.value };
                          setEnv(next);
                        }}
                        placeholder={mode === "edit" ? "（留空保持原值）" : "value"}
                        className="flex-1"
                      />
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        onClick={() => setEnv(env.filter((_, i) => i !== idx))}
                        aria-label="删除"
                      >
                        <X className="h-4 w-4" />
                      </Button>
                    </div>
                  ))}
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => setEnv([...env, { name: "", value: "" }])}
                    className="w-full"
                  >
                    <Plus className="h-3 w-3" />
                    添加环境变量
                  </Button>
                </div>
              </div>
            </>
          )}

          {(transport === "sse" || transport === "http" || transport === "streamable_http") && (
            <>
              <div className="space-y-1.5">
                <Label htmlFor="mcp-url">URL</Label>
                <Input
                  id="mcp-url"
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  placeholder="https://api.example.com/mcp/sse"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="mcp-headers">Headers（JSON 对象）</Label>
                <textarea
                  id="mcp-headers"
                  value={headersText}
                  onChange={(e) => setHeadersText(e.target.value)}
                  placeholder='{"Authorization": "Bearer xxx"}'
                  rows={3}
                  className="flex w-full rounded-md border border-input bg-background px-3 py-2 font-mono text-xs shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                />
              </div>
            </>
          )}

          {error && (
            <p className="text-sm text-destructive">{error}</p>
          )}

          {/* Test-connection result banner. Stays visible until the user
              edits a field (useEffect on form fields clears it) or runs
              the test again. */}
          {testResult && (
            <div
              role="status"
              className={cn(
                "rounded-md border px-3 py-2 text-xs",
                testResult.ok
                  ? "border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-100"
                  : "border-red-200 bg-red-50 text-red-900 dark:border-red-900 dark:bg-red-950/60 dark:text-red-100",
              )}
            >
              <div className="flex items-start gap-2">
                {testResult.ok ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                ) : (
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                )}
                <div className="flex-1 space-y-1">
                  <div className="font-medium">
                    {testResult.ok
                      ? `连接成功（${testResult.latency_ms} ms）— 加载到 ${testResult.tool_count} 个工具`
                      : `连接失败（${testResult.latency_ms} ms）`}
                  </div>
                  {testResult.ok && testResult.tool_names.length > 0 && (
                    <div className="font-mono text-[11px] opacity-80">
                      {testResult.tool_names.slice(0, 6).join(", ")}
                      {testResult.tool_names.length > 6 && ` … 等 ${testResult.tool_names.length} 个`}
                    </div>
                  )}
                  {!testResult.ok && testResult.error && (
                    <div className="font-mono text-[11px] opacity-90 break-all">
                      {testResult.error}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          <DialogFooter className="gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={handleTest}
              disabled={testing || submitting}
              className="gap-1"
            >
              {testing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Plug className="h-3.5 w-3.5" />
              )}
              {testing ? "测试中…" : "测试连接"}
            </Button>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              取消
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting ? "保存中…" : "保存"}
            </Button>
          </DialogFooter>
        </form>

        {mounted && hoverT && hoverAnchor && createPortal(
          <div
            id={`mcp-transport-hint-${hoverT}`}
            role="tooltip"
            style={{
              position: "fixed",
              left: hoverAnchor.left,
              top: hoverAnchor.top,
              transform: "translate(-50%, calc(-100% - 8px))",
            }}
            className="z-[9999] w-72 rounded-md border border-zinc-200 bg-white px-3 py-2 text-xs text-zinc-900 shadow-2xl pointer-events-none whitespace-pre-line dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-50"
          >
            {TRANSPORT_HINTS[hoverT]}
            <span
              aria-hidden
              className="absolute left-1/2 top-full -mt-px h-2 w-2 -translate-x-1/2 rotate-45 border-b border-r border-zinc-200 bg-white dark:border-zinc-700 dark:bg-zinc-950"
            />
          </div>,
          document.body
        )}
      </DialogContent>
    </Dialog>
  );
}