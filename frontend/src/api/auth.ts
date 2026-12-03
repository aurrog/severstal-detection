import { ApiError, request } from "./http";
import type { User } from "../types/auth";

export function login(username: string, password: string): Promise<User> {
  return request("/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
}

export async function getMe(signal?: AbortSignal): Promise<User | null> {
  try {
    return await request("/me", { signal });
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return null;
    throw error;
  }
}

export async function logout(): Promise<void> {
  try {
    await request("/session", { method: "DELETE" });
  } catch (error) {
    if (!(error instanceof ApiError && error.status === 401)) throw error;
  }
}
