"use client";
import { useState, useEffect } from "react";
import { KeyRound, Copy, RotateCw, Check } from "lucide-react";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { WidgetAgent, WidgetToken } from "@/lib/types/admin";

type Mode = "create" | "edit";

interface Props {
  mode: Mode;
  initial: WidgetToken | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSubmit: (data: {
    name: string;
    site_url: string | null;
    widget_agent_id: string;
    enabled: boolean;
  }) => Promise<void>;
  /** Optional rotate handler (edit mode only). Returns the new plaintext. */
  onRotate?: (id: string) => Promise<{ token: string }>;
  availableAgents: WidgetAgent[];
}

export function WidgetTokenDialog({
  mode, initial, open, onOpenChange, onSubmit, onRotate, availableAgents,
}: Props) {
  const [name, setName] = useState("");
  const [siteUrl, setSiteUrl] = useState("");
  const [agentId, setAgentId] = useState<string>("");
  const [enabled, setEnabled] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [rotating, setRotating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  // Tracks rotate results so we can show the freshly-issued plaintext
  // after a rotate completes (the dialog stays open).
  const [rotatedToken, setRotatedToken] = useState<string | null>(null);

  // Reset on open
  useEffect(() => {
    if (!open) return;
    if (mode === "edit" && initial) {
      setName(initial.name);
      setSiteUrl(initial.site_url ?? "");
      setAgentId(initial.widget_agent_id);
      setEnabled(initial.enabled);
      setRotatedToken(null);
    } else {
      setName(""); setSiteUrl(""); setAgentId(availableAgents[0]?.id ?? "");
      setEnabled(true);
      setRotatedToken(null);
    }
    setError(null);
    setCopied(false);
  }, [open, mode, initial, availableAgents]);

  const displayToken = rotatedToken ?? (initial?.token ?? "");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (!name.trim()) {
      setError("名称必填");
      return;
    }
    if (!agentId) {
      setError("必须选择一个 widget agent");
      return;
    }
    try {
      setSubmitting(true);
      await onSubmit({
        name: name.trim(),
        site_url: siteUrl.trim() || null,
        widget_agent_id: agentId,
        enabled,
      });
      onOpenChange(false);
    } catch (e) {
      setError((e as Error).message || "提交失败");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRotate() {
    if (!onRotate || !initial) return;
    try {
      setRotating(true);
      const result = await onRotate(initial.id);
      setRotatedToken(result.token);
    } catch (e) {
      setError((e as Error).message || "rotate 失败");
    } finally {
      setRotating(false);
    }
  }

  async function copyToken() {
    if (!displayToken) return;
    try {
      await navigator.clipboard.writeText(displayToken);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setError("复制失败");
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <KeyRound className="h-4 w-4" />
            {mode === "create" ? "新建 Widget Token" : `编辑 ${initial?.name ?? ""}`}
          </DialogTitle>
          <DialogDescription>
            站点级 API key。访客通过 <code>X-Widget-Token</code> 头携带。
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="wt-name">名称</Label>
            <Input id="wt-name" value={name} onChange={(e) => setName(e.target.value)} required />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="wt-url">站点 URL（仅备注）</Label>
            <Input
              id="wt-url"
              value={siteUrl}
              onChange={(e) => setSiteUrl(e.target.value)}
              placeholder="https://customer-site.com"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="wt-agent">Widget Agent</Label>
            <select
              id="wt-agent"
              value={agentId}
              onChange={(e) => setAgentId(e.target.value)}
              className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
              required
            >
              <option value="">（选择 agent）</option>
              {availableAgents.map((a) => (
                <option key={a.id} value={a.id}>{a.name}</option>
              ))}
            </select>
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

          {mode === "edit" && initial && (
            <div className="space-y-1.5 border-t pt-3">
              <Label className="flex items-center gap-2">
                <KeyRound className="h-3.5 w-3.5" /> Token
              </Label>
              <div className="flex gap-2">
                <Input
                  readOnly
                  value={displayToken}
                  className="font-mono text-xs"
                  onClick={(e) => (e.target as HTMLInputElement).select()}
                />
                <Button type="button" variant="outline" size="sm" onClick={copyToken}>
                  {copied ? <Check className="h-3.5 w-3.5 text-emerald-500" /> : <Copy className="h-3.5 w-3.5" />}
                </Button>
                {onRotate && (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={handleRotate}
                    disabled={rotating}
                  >
                    <RotateCw className={"mr-1 h-3.5 w-3.5 " + (rotating ? "animate-spin" : "")} />
                    {rotating ? "轮换中…" : "轮换"}
                  </Button>
                )}
              </div>
              <p className="text-xs text-muted-foreground">
                轮换后旧 token 立即失效（仍可查历史会话，但不能再发新消息）。
              </p>
            </div>
          )}

          {error && <p className="text-sm text-destructive">{error}</p>}

          <DialogFooter className="gap-2">
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              取消
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting ? "保存中…" : "保存"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}