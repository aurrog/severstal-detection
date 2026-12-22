export type Role = "operator" | "engineer" | "manager" | "admin";

export interface User {
  id: string;
  username: string;
  role: Role;
  can_force_segmentation: boolean;
}
