"use client";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import type { User } from "@jlmlh/shared-types";
import { authApi } from "@/lib/api/auth";
import { tokens } from "./tokens";

interface AuthState {
  user: User | null;
  loading: boolean;
  signIn: (access: string, refresh: string, user: User) => void;
  signOut: () => void;
}

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!tokens.access) { setLoading(false); return; }
    authApi.me()
      .then(setUser)
      .catch(() => tokens.clear())
      .finally(() => setLoading(false));
  }, []);

  const signIn = useCallback((access: string, refresh: string, u: User) => {
    tokens.set(access, refresh);
    setUser(u);
  }, []);

  const signOut = useCallback(() => {
    tokens.clear();
    setUser(null);
  }, []);

  return (
    <Ctx.Provider value={{ user, loading, signIn, signOut }}>
      {children}
    </Ctx.Provider>
  );
}

export function useAuth() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth must be used inside AuthProvider");
  return v;
}
