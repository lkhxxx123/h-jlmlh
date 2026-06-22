"use client";
import { useState, useEffect } from "react";
import { BookOpen, RefreshCw } from "lucide-react";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { KnowledgeBase, KnowledgeBaseTestResult } from "@/lib/types/admin";

type Mode = "create" | "edit";

interface Props {
  mode: Mode;
  initial: KnowledgeBase | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSubmit: (data: {
    name: string;
    description: string | null;
    api_url: string;
    api_key: string | null;
    response_format: string;
    enabled: boolean;
  }) => Promise<void>;
  /** Optional "测试连接" callback. Mirrors `LlmSourceDialog.onTest`:
   * create mode calls test-config with the form body, edit mode calls
   * /{id}/test using the saved row. KB doesn't track health stats so
   * the result is purely informational. */
  onTest?: (body: Parameters<Props["onSubmit"]>[0]) => Promise<KnowledgeBaseTestResult>;
}

export function KnowledgeBaseDialog({ mode, initial, open, onOpenChange, onSubmit, onTest }: Props) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [apiUrl, setApiUrl] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [responseFormat, setResponseFormat] = useState("auto");
  const [enabled, setEnabled] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [testing, setTesting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<KnowledgeBaseTestResult | null>(null);

  useEffect(() => {
    if (!open) return;
    if (mode === "edit" && initial) {
      setName(initial.name);
      setDescription(initial.description ?? "");
      setApiUrl(initial.api_url);
      setApiKey("");  // never pre-fill — admin must re-enter to change
      setResponseFormat(initial.response_format);
      setEnabled(initial.enabled);
    } else {
      setName("");
      setDescription("");
      setApiUrl("");
      setApiKey("");
      setResponseFormat("auto");
      setEnabled(true);
    }
    setError(null);
    setTestResult(null);
  }, [open, mode, initial]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (!name.trim()) {
      setError("名称必填");
      return;
    }
    if (!apiUrl.trim()) {
      setError("API URL 必填");
      return;
    }
    try {
      setSubmitting(true);
      await onSubmit({
        name: name.trim(),
        description: description.trim() || null,
        api_url: apiUrl.trim(),
        // null = "don't change" on edit; "" = explicitly clear; non-empty = replace
        api_key: apiKey === "" ? null : apiKey,
        response_format: responseFormat.trim() || "auto",
        enabled,
      });
      onOpenChange(false);
    } catch (e) {
      setError((e as Error).message || "提交失败");
    } finally {
      setSubmitting(false);
    }
  }

  function buildBody() {
    return {
      name: name.trim(),
      description: description.trim() || null,
      api_url: apiUrl.trim(),
      api_key: apiKey === "" ? null : apiKey,
      response_format: responseFormat.trim() || "auto",
      enabled,
    };
  }

  async function handleTest() {
    if (!onTest) return;
    if (!apiUrl.trim()) {
      setError("API URL 必填才能测试");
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
            <BookOpen className="h-4 w-4" />
            {mode === "create" ? "新建知识库" : `编辑 ${initial?.name ?? ""}`}
          </DialogTitle>
          <DialogDescription>
            配置外部 RAG / 搜索 API。agent 检索时会调用此端点。
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="kb-name">名称</Label>
            <Input id="kb-name" value={name} onChange={(e) => setName(e.target.value)} required />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="kb-desc">描述</Label>
            <Input
              id="kb-desc"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="公司内部文档"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="kb-url">API URL</Label>
            <Input
              id="kb-url"
              value={apiUrl}
              onChange={(e) => setApiUrl(e.target.value)}
              placeholder="https://kb.internal/v1/search"
              required
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="kb-key" className="flex items-center gap-2">
              API Key
              <span className="text-xs text-muted-foreground">（保存时加密；留空 = 保留原值）</span>
            </Label>
            <Input
              id="kb-key"
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder={mode === "edit" && initial?.has_api_key ? "已设置；重新输入覆盖" : "sk-..."}
              autoComplete="off"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="kb-fmt">响应格式</Label>
            <select
              id="kb-fmt"
              value={responseFormat}
              onChange={(e) => setResponseFormat(e.target.value)}
              className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
            >
              <option value="auto">auto（自动识别）</option>
              <option value="results">results[]</option>
              <option value="documents">documents[]</option>
              <option value="data.items">data.items</option>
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

          {testResult && (
            <div className={
              "rounded-md border px-3 py-2 text-xs " +
              (testResult.ok
                ? "border-emerald-500/40 bg-emerald-500/5 text-emerald-700 dark:text-emerald-300"
                : "border-rose-500/40 bg-rose-500/5 text-rose-700 dark:text-rose-300")
            }>
              {testResult.ok ? (
                <span>✓ 连接成功（HTTP {testResult.status_code}，{testResult.latency_ms}ms）</span>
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