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

export interface FrameMetadata {
  sheet_id?: string;
  batch_id?: string;
  captured_at?: string;
}

export interface Frame {
  frame_id: string;
  source: "line" | "manual";
  line_id: string | null;
  run_id: string | null;
  sequence_no: number | null;
  received_at: string;
  sheet_id: string | null;
  batch_id: string | null;
  captured_at: string | null;
  inspection: {
    status: InspectionStatus;
    model_version: string;
    threshold: number;
    probability: number | null;
    error_code: string | null;
    segmentation_status: SegmentationStatus | null;
    segmentation_error_code: string | null;
    forced_segmentation_requested_at: string | null;
    masks: Array<{ class_id: number; area_pixels: number; area_fraction: number; url: string }>;
  };
}

export type ReviewDecision = "confirmed_defect" | "no_defect" | "needs_recheck";
export type Recommendation = "pending" | "no_defect" | "review";

export interface Review {
  revision: number;
  reviewer: string;
  decision: ReviewDecision;
  comment: string | null;
  created_at: string;
}

export interface FrameDetails extends Frame {
  can_force_segmentation: boolean;
  can_review: boolean;
  recommendation: Recommendation;
  reviews: Review[];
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
export const getFrame = (frameId: string, signal: AbortSignal): Promise<FrameDetails> => request(framePath(frameId), { signal });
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

export function uploadImage(file: File, metadata: FrameMetadata, key: string, signal: AbortSignal): Promise<{ frame_id: string }> {
  const body = new FormData();
  body.append("file", file);
  for (const [field, value] of Object.entries(metadata)) {
    if (value) body.append(field, value);
  }
  return request("/uploads", { method: "POST", headers: { "Idempotency-Key": key }, body, signal });
}

export function forceSegmentation(frameId: string, key: string): Promise<FrameDetails> {
  return request(`${framePath(frameId)}/segmentation`, { method: "POST", headers: { "Idempotency-Key": key } });
}

export function saveReview(frameId: string, decision: ReviewDecision, comment: string, revision: number): Promise<FrameDetails> {
  return request(`${framePath(frameId)}/review`, {
    method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decision, comment, expected_revision: revision }),
  });
}
