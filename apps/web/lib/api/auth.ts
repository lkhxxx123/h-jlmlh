import { apiFetch } from "./client";
import type { User, AuthTokens, LoginRequest, RegisterRequest } from "@jlmlh/shared-types";

export const authApi = {
  register: (body: RegisterRequest) =>
    apiFetch<AuthTokens & { user: User }>("/auth/register", {
      method: "POST", body: JSON.stringify(body), auth: false,
    }),
  login: (body: LoginRequest) =>
    apiFetch<AuthTokens & { user: User }>("/auth/login", {
      method: "POST", body: JSON.stringify(body), auth: false,
    }),
  me: () => apiFetch<User>("/auth/me"),
};
