"use client";
import { useState, useEffect } from "react";
import { Cpu, RefreshCw } from "lucide-react";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { LlmSource, LlmSourceTestResult } from "@/lib/types/admin";

type Mode = "create" | "edit";

interface Props {
  mode: Mode;
  initial: LlmSource | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Submit handler. In create mode returns the full body (api_key is
   * included or null). In edit mode the body must use the triple-state
   * api_key contract: omit = leave alone, "" = clear, value = replace. */
  onSubmit: (data: {
    name: string;
    provider: "openai" | "anthropic";
    api_key: string | null;
    base_url: string | null;
    default_model: string | null;
    weight: number;
    enabled: boolean;
    reset_health?: boolean;
  }) => Promise<void>;
  /** Optional "测试连接" callback. Receives the candidate body to probe
   * with (so it can call test-config in create mode and test in edit
   * mode). Returns the result to display inline. */
  onTest?: (body: Parameters<Props["onSubmit"]>[0]) => Promise<LlmSourceTestResult>;
}

const PROVIDER_DEFAULTS: Record<"openai" | "anthropic", { baseUrl: string; model: string }> = {
  openai: { baseUrl: "https://api.openai.com/v1", model: "gpt-4o-mini" },
  anthropic: { baseUrl: "https://api.anthropic.com", model: "claude-sonnet-4-6" },
};

export function LlmSourceDialog({ mode, initial, open, onOpenChange, onSubmit, onTest }: Props) {
  const [name, setName] = useState("");
  const [provider, setProvider] = useState<"openai" | "anthropic">("anthropic");
  const [apiKey, setApiKey] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [defaultModel, setDefaultModel] = useState("");
  const [weight, setWeight] = useState(1);
  const [enabled, setEnabled] = useState(true);
  const [resetHealth, setResetHealth] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [testing, setTesting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<LlmSourceTestResult | null>(null);

  useEffect(() => {
    if (!open) return;
    if (mode === "edit" && initial) {
      setName(initial.name);
      setProvider(initial.provider);
      setApiKey("");  // never pre-fill — admin must re-enter to change
      setBaseUrl(initial.base_url ?? "");
      setDefaultModel(initial.default_model ?? "");
      setWeight(initial.weight);
      setEnabled(initial.enabled);
      setResetHealth(false);
    } else {
      setName("");
      setProvider("anthropic");
      setApiKey("");
      setBaseUrl("");
      setDefaultModel("");
      setWeight(1);
      setEnabled(true);
      setResetHealth(false);
    }
    setError(null);
    setTestResult(null);
  }, [open, mode, initial]);

  function buildBody() {
    return {
      name: name.trim(),
      provider,
      api_key: apiKey === "" ? null : apiKey,
      base_url: baseUrl.trim() || null,
      default_model: defaultModel.trim() || null,
      weight,
      enabled,
      ...(mode === "edit" ? { reset_health: resetHealth } : {}),
    };
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (!name.trim()) {
      setError("名称必填");
      return;
    }
    if (mode === "create" && !apiKey.trim()) {
      setError("API Key 必填");
      return;
    }
    try {
      setSubmitting(true);
      await onSubmit(buildBody());
      onOpenChange(false);
    } catch (e) {
      setError((e as Error).message || "提交失败");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleTest() {
    if (!onTest) return;
    if (mode === "create" && !apiKey.trim()) {
      setError("API Key 必填才能测试");
      return;
    }
    setError(null);
    setTestResult(null);
    try {
      setTesting(true);
      const result = await onTest(buildBody());
      setTestResult(result);
    } catch (e) {
      setError((e as Error).message || "测试失败");
    } finally {
      setTesting(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Cpu className="h-4 w-4" />
            {mode === "create" ? "新建 LLM 源" : `编辑 ${initial?.name ?? ""}`}
          </DialogTitle>
          <DialogDescription>
            配置一个上游 LLM 提供商凭据。系统按权重随机挑选，运行时遇 429/5xx 自动切换。
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="llm-name">名称</Label>
            <Input id="llm-name" value={name} onChange={(e) => setName(e.target.value)} required />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="llm-provider">Provider</Label>
            <select
              id="llm-provider"
              value={provider}
              onChange={(e) => setProvider(e.target.value as "openai" | "anthropic")}
              className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
            >
              <option value="anthropic">Anthropic</option>
              <option value="openai">OpenAI</option>
            </select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="llm-key" className="flex items-center gap-2">
              API Key
              <span className="text-xs text-muted-foreground">（保存时加密；留空 = 保留原值）</span>
            </Label>
            <Input
              id="llm-key"
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder={
                mode === "edit" && initial?.has_api_key
                  ? "已设置；重新输入覆盖"
                  : provider === "openai"
                    ? "sk-..."
                    : "sk-ant-..."
              }
              autoComplete="off"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="llm-url">Base URL（可选）</Label>
            <Input
              id="llm-url"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder={PROVIDER_DEFAULTS[provider].baseUrl}
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="llm-model">默认模型（可选）</Label>
            <Input
              id="llm-model"
              value={defaultModel}
              onChange={(e) => setDefaultModel(e.target.value)}
              placeholder={PROVIDER_DEFAULTS[provider].model}
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="llm-weight">权重（1-100，数字越大流量越多）</Label>
            <Input
              id="llm-weight"
              type="number"
              min={1}
              max={100}
              value={weight}
              onChange={(e) => setWeight(Math.max(1, Math.min(100, Number(e.target.value) || 1)))}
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

          {mode === "edit" && (
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={resetHealth}
                onChange={(e) => setResetHealth(e.target.checked)}
                className="h-4 w-4 rounded border-border"
              />
              重置健康统计（清空成功/失败计数 + 熔断）
            </label>
          )}

          {testResult && (
            <div className={
              "rounded-md border px-3 py-2 text-xs " +
              (testResult.ok
                ? "border-emerald-500/40 bg-emerald-500/5 text-emerald-700 dark:text-emerald-300"
                : "border-rose-500/40 bg-rose-500/5 text-rose-700 dark:text-rose-300")
            }>
              {testResult.ok ? (
                <span>✓ 连接成功（{testResult.latency_ms}ms，{testResult.model_used}）</span>
              ) : (
                <span>✗ 连接失败：{testResult.error}</span>
              )}
            </div>
          )}

          {error && <p className="text-sm text-destructive">{error}</p>}

          <DialogFooter className="gap-2">
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              取消
            </Button>
            {onTest && (
              <Button type="button" variant="outline" onClick={handleTest} disabled={testing}>
                <RefreshCw className={"mr-1 h-3.5 w-3.5 " + (testing ? "animate-spin" : "")} />
                {testing ? "测试中…" : "测试连接"}
              </Button>
            )}
            <Button type="submit" disabled={submitting}>
              {submitting ? "保存中…" : "保存"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}