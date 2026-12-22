import { request } from "./http";
import type { Role, User } from "../types/auth";

export interface UserAccess {
  role: Role;
  can_force_segmentation: boolean;
  line_ids: string[];
}

export interface ManagedUser extends User {
  line_ids: string[];
}

export const getUsers = (signal: AbortSignal): Promise<{ users: ManagedUser[]; lines: Record<string, string> }> =>
  request("/admin/users", { signal });

export function createUser(value: UserAccess & { username: string; password: string }): Promise<ManagedUser> {
  return request("/admin/users", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(value),
  });
}

export function saveAccess(id: string, value: UserAccess): Promise<ManagedUser> {
  return request(`/admin/users/${encodeURIComponent(id)}/access`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(value),
  });
}

export function deleteUser(id: string): Promise<void> {
  return request(`/admin/users/${encodeURIComponent(id)}`, { method: "DELETE" });
}
