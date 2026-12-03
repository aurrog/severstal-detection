import { request } from "./http";

export type RunStatus = "starting" | "running" | "stopping" | "completed" | "stopped" | "failed" | "timed_out";
export type InspectionStatus = "queued" | "processing" | "completed" | "failed";
export type SegmentationStatus = "unavailable" | "skipped_below_threshold" | "pending" | "completed" | "failed";

export interface Run {
  run_id: string;
  line_id: string;
  status: RunStatus;
  duration_seconds: number;
  created_at: string;
  reason: string | null;
  can_stop: boolean;
}

export interface Line {
  line_id: string;
  name: string;
  active_run: Run | null;
  default_duration_seconds: number;
  max_duration_seconds: number;
}

export interface RunDetails extends Run {
  counts: Record<InspectionStatus | "received", number>;
}

export interface Frame {
  frame_id: string;
  source: "line" | "manual";
  run_id: string | null;
  sequence_no: number | null;
  received_at: string;
  inspection: {
    status: InspectionStatus;
    threshold: number;
    probability: number | null;
    error_code: string | null;
    segmentation_status: SegmentationStatus | null;
    segmentation_error_code: string | null;
    masks: Array<{ class_id: number; area_pixels: number; url: string }>;
  };
}

export type PageRequest<T> = (offset: number, limit: number, signal: AbortSignal) => Promise<T[]>;

const linePath = (lineId: string) => `/lines/${encodeURIComponent(lineId)}`;
const runPath = (runId: string) => `/runs/${encodeURIComponent(runId)}`;
const framePath = (frameId: string) => `/frames/${encodeURIComponent(frameId)}`;

function page<T>(path: string, offset: number, limit: number, signal: AbortSignal): Promise<T[]> {
  return request(`${path}?offset=${offset}&limit=${limit}`, { signal });
}

export const getLines = (signal: AbortSignal): Promise<Line[]> => request("/lines", { signal });
export const getLineQueue = (lineId: string, ...args: Parameters<PageRequest<Frame>>) =>
  page<Frame>(`${linePath(lineId)}/queue`, ...args);
export const getLineRuns = (lineId: string, ...args: Parameters<PageRequest<Run>>) =>
  page<Run>(`${linePath(lineId)}/runs`, ...args);
export const getRunFrames = (runId: string, ...args: Parameters<PageRequest<Frame>>) =>
  page<Frame>(`${runPath(runId)}/frames`, ...args);
export const getUploads: PageRequest<Frame> = (...args) => page("/uploads", ...args);

export const getRun = (runId: string, signal: AbortSignal): Promise<RunDetails> => request(runPath(runId), { signal });
export const getFrame = (frameId: string, signal: AbortSignal): Promise<Frame> => request(framePath(frameId), { signal });
export const imageUrl = (frameId: string) => `/api${framePath(frameId)}/image`;

export function startRun(lineId: string, seconds: number, key: string): Promise<Run> {
  return request(`${linePath(lineId)}/runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": key },
    body: JSON.stringify({ duration_seconds: seconds }),
  });
}

export function stopRun(runId: string): Promise<Run> {
  return request(`${runPath(runId)}/stop`, { method: "POST" });
}

export function uploadImage(file: File, key: string, signal: AbortSignal): Promise<{ frame_id: string }> {
  const body = new FormData();
  body.append("file", file);
  return request("/uploads", { method: "POST", headers: { "Idempotency-Key": key }, body, signal });
}
