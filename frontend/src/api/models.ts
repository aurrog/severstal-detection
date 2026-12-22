import { request } from "./http";
import type { PageRequest } from "./operations";

export type ModelKind = "classifier" | "segmenter";

interface ModelVersion {
  id: string;
  kind: ModelKind;
  sha256: string;
  threshold: number;
  registry_version: string;
  created_at: string;
}

export interface ModelCatalog {
  active: Record<ModelKind, string | null>;
  versions: ModelVersion[];
}

export interface AuditEvent {
  id: string;
  action: string;
  subject: string;
  actor_id: string | null;
  details: Record<string, unknown>;
  occurred_at: string;
  mlflow_run_id: string | null;
}

export function getModels(signal: AbortSignal): Promise<ModelCatalog> {
  return request("/admin/models", { signal });
}

export function activateModel(kind: ModelKind, id: string): Promise<ModelVersion> {
  return request(`/admin/models/${kind}/active`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version_id: id }),
  });
}

export const getAudit: PageRequest<AuditEvent> = (offset, limit, signal) =>
  request(`/admin/audit?offset=${offset}&limit=${limit}`, { signal });
