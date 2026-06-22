export type Role = "user" | "assistant" | "system" | "tool";

export interface User {
  id: string;
  email: string;
  display_name: string;
  default_model: string | null;
  is_admin: boolean;
  created_at: string;
}

export interface AuthTokens {
  access_token: string;
  refresh_token: string;
  expires_in: number;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface RegisterRequest {
  email: string;
  password: string;
  display_name?: string;
}