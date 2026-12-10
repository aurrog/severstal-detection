import { request } from "./http";
import type { Frame } from "./operations";

export type ReportFilters = Record<string, string>;

interface LineMetrics {
  line_id: string;
  received: number;
  pending: number;
  completed: number;
  failed: number;
  classified: number;
  above_threshold: number;
  segmented: number;
}

export interface Analytics {
  lines: LineMetrics[];
  classes: Array<{ class_id: number; count: number }>;
}

export function getJournal(filters: ReportFilters, offset: number, limit: number, signal: AbortSignal): Promise<Frame[]> {
  const params = new URLSearchParams({ ...filters, offset: String(offset), limit: String(limit) });
  return request(`/journal?${params}`, { signal });
}

export function getAnalytics(filters: ReportFilters, signal: AbortSignal): Promise<Analytics> {
  const params = new URLSearchParams(filters);
  return request(`/analytics?${params}`, { signal });
}
