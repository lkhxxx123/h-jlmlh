"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { authApi } from "@/lib/api/auth";
import { useAuth } from "@/lib/auth/context";
import { ApiError } from "@/lib/api/client";

export default function RegisterPage() {
  const router = useRouter();
  const { signIn } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErr(null); setBusy(true);
    try {
      const r = await authApi.register({
        email, password,
        display_name: displayName || undefined,
      });
      signIn(r.access_token, r.refresh_token, r.user);
      router.replace("/");
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "注册失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader><CardTitle>注册</CardTitle></CardHeader>
      <CardContent>
        <form onSubmit={submit} className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="email">邮箱</Label>
            <Input id="email" type="email" value={email}
              onChange={(e) => setEmail(e.target.value)} required />
          </div>
          <div className="space-y-2">
            <Label htmlFor="name">显示名（可选）</Label>
            <Input id="name" value={displayName}
              onChange={(e) => setDisplayName(e.target.value)} />
          </div>
          <div className="space-y-2">
            <Label htmlFor="password">密码（至少 8 位）</Label>
            <Input id="password" type="password" value={password} minLength={8}
              onChange={(e) => setPassword(e.target.value)} required />
          </div>
          {err && <p className="text-sm text-red-500">{err}</p>}
          <Button type="submit" className="w-full" disabled={busy}>
            {busy ? "注册中…" : "注册"}
          </Button>
          <p className="text-sm text-center text-muted-foreground">
            已有账号？<Link href="/login" className="underline">登录</Link>
          </p>
        </form>
      </CardContent>
    </Card>
  );
}
