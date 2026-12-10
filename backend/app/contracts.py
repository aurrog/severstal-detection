from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from line_simulator.protocol import WorkEnded

RunStatus = Literal["starting", "running", "stopping", "completed", "stopped", "failed", "timed_out"]
InspectionStatus = Literal["queued", "processing", "completed", "failed"]
SegmentationStatus = Literal["unavailable", "skipped_below_threshold", "pending", "completed", "failed"]
Role = Literal["operator", "engineer", "manager", "admin"]
FrameSource = Literal["line", "manual"]
ReviewDecision = Literal["confirmed_defect", "no_defect", "needs_recheck"]
Recommendation = Literal["pending", "no_defect", "review"]


class Account(BaseModel):
    id: UUID
    username: str
    role: Role
    can_force_segmentation: bool


class RunView(BaseModel):
    run_id: UUID
    line_id: str
    status: RunStatus
    duration_seconds: int
    created_at: datetime
    activated_at: datetime | None
    ended_at: datetime | None
    reason: str | None
    end_event: WorkEnded | None
    can_stop: bool


class LineView(BaseModel):
    line_id: str
    name: str
    active_run: RunView | None
    default_duration_seconds: int
    max_duration_seconds: int


class RunCounts(BaseModel):
    received: int
    queued: int
    processing: int
    completed: int
    failed: int


class RunDetails(RunView):
    counts: RunCounts


class RunAcknowledgement(BaseModel):
    run_id: UUID
    status: RunStatus


class FrameAcknowledgement(BaseModel):
    frame_id: UUID
    inspection_id: UUID


class MaskView(BaseModel):
    class_id: Literal[1, 2, 3, 4]
    width: int
    height: int
    area_pixels: int
    area_fraction: float
    url: str


class InspectionView(BaseModel):
    inspection_id: UUID
    status: InspectionStatus
    model_version: str
    threshold: float
    probability: float | None
    segmentation_status: SegmentationStatus | None
    segmentation_model_version: str | None
    segmentation_threshold: float | None
    segmentation_error_code: str | None
    forced_segmentation_requested_at: datetime | None
    masks: list[MaskView]
    attempts: int
    error_code: str | None
    queued_at: datetime
    started_at: datetime | None
    classified_at: datetime | None
    finished_at: datetime | None


class FrameView(BaseModel):
    frame_id: UUID
    source: FrameSource
    line_id: str | None
    run_id: UUID | None
    sequence_no: int | None
    mime: Literal["image/jpeg", "image/png"]
    size_bytes: int
    width: int
    height: int
    received_at: datetime
    sheet_id: str | None
    batch_id: str | None
    captured_at: datetime | None
    inspection: InspectionView


class ReviewView(BaseModel):
    revision: int
    reviewer: str
    decision: ReviewDecision
    comment: str | None
    created_at: datetime


class FrameDetails(FrameView):
    can_force_segmentation: bool
    can_review: bool
    recommendation: Recommendation
    reviews: list[ReviewView]
