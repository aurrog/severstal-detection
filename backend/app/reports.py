from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import JSON, column, func, select, true

from .auth import current_user
from .contracts import FrameSource, FrameView, InspectionStatus, ReviewDecision, SegmentationStatus
from .db import frames, inspections, runs
from .errors import ApiError
from .images import FRAME_SOURCE, frame_access, frame_query, frame_view
from .reviews import latest_decision

router = APIRouter(prefix="/api", tags=["Журнал и аналитика"])
DefectClass = Literal[1, 2, 3, 4]


class ReportFilters(BaseModel):
    received_from: AwareDatetime | None = None
    received_before: AwareDatetime | None = None
    source: FrameSource | None = None
    line_id: str | None = Field(default=None, max_length=32)
    status: InspectionStatus | None = None
    segmentation_status: SegmentationStatus | None = None
    class_id: Annotated[int, Field(ge=1, le=4)] | None = None
    model_version: str | None = Field(default=None, max_length=100)
    sheet_id: str | None = Field(default=None, max_length=80)
    batch_id: str | None = Field(default=None, max_length=80)
    review_decision: ReviewDecision | Literal["unreviewed"] | None = None


class JournalFilters(ReportFilters):
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class AnalyticsLine(BaseModel):
    line_id: str
    received: int
    pending: int
    completed: int
    failed: int
    classified: int
    above_threshold: int
    segmented: int


class AnalyticsClass(BaseModel):
    class_id: DefectClass
    count: int


class AnalyticsView(BaseModel):
    lines: list[AnalyticsLine]
    classes: list[AnalyticsClass]


def defect_masks():
    return func.json_array_elements(inspections.c.masks).table_valued(column("value", JSON)).alias("mask")


def report_conditions(filters: ReportFilters, user):
    if (filters.received_from is not None and filters.received_before is not None
            and filters.received_from >= filters.received_before):
        raise ApiError(422, "invalid_date_range")

    conditions = [frame_access(user["id"], include_uploads=user["role"] != "manager")]
    for field, database_column in (
        ("source", frames.c.source), ("line_id", runs.c.line_id), ("status", inspections.c.status),
        ("segmentation_status", inspections.c.segmentation_status), ("model_version", inspections.c.model_version),
        ("sheet_id", frames.c.sheet_id), ("batch_id", frames.c.batch_id),
    ):
        value = getattr(filters, field)
        if value is not None:
            conditions.append(database_column == value)
    if filters.received_from is not None:
        conditions.append(frames.c.received_at >= filters.received_from)
    if filters.received_before is not None:
        conditions.append(frames.c.received_at < filters.received_before)
    if filters.review_decision == "unreviewed":
        conditions.append(latest_decision().is_(None))
    elif filters.review_decision is not None:
        conditions.append(latest_decision() == filters.review_decision)
    if filters.class_id is not None:
        mask = defect_masks().alias("matching_mask").c.value
        conditions.append(select(1).where(
            mask["class_id"].as_integer() == filters.class_id, mask["area_pixels"].as_integer() > 0,
        ).exists())
    return conditions


@router.get("/journal", response_model=list[FrameView])
def journal(filters: Annotated[JournalFilters, Query()], request: Request, user=Depends(current_user)):
    query = (frame_query().where(*report_conditions(filters, user))
             .order_by(frames.c.received_at.desc(), frames.c.id.desc()).limit(filters.limit).offset(filters.offset))
    with request.app.state.engine.connect() as conn:
        return [frame_view(row) for row in conn.execute(query).mappings()]


@router.get("/analytics", response_model=AnalyticsView)
def analytics(filters: Annotated[ReportFilters, Query()], request: Request, user=Depends(current_user)):
    if user["role"] != "manager":
        raise ApiError(403, "manager_required")

    conditions = report_conditions(filters, user)
    summary = (
        select(
            runs.c.line_id, func.count().label("received"),
            func.count().filter(inspections.c.status.in_(("queued", "processing"))).label("pending"),
            func.count().filter(inspections.c.status == "completed").label("completed"),
            func.count().filter(inspections.c.status == "failed").label("failed"),
            func.count(inspections.c.probability).label("classified"),
            func.count().filter(inspections.c.probability >= inspections.c.threshold).label("above_threshold"),
            func.count().filter(inspections.c.segmentation_status == "completed").label("segmented"),
        ).select_from(FRAME_SOURCE).where(*conditions).group_by(runs.c.line_id).order_by(runs.c.line_id)
    )
    masks = defect_masks()
    class_id = masks.c.value["class_id"].as_integer()
    classes = (
        select(class_id.label("class_id"), func.count(frames.c.id.distinct()).label("count"))
        .select_from(FRAME_SOURCE.join(masks, true())).where(
            *conditions, masks.c.value["area_pixels"].as_integer() > 0,
        ).group_by(class_id)
    )
    with request.app.state.engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        grouped = conn.execute(summary).mappings().all()
        counts = dict(conn.execute(classes).tuples().all())
    return {"lines": grouped, "classes": [{"class_id": i, "count": counts.get(i, 0)} for i in range(1, 5)]}
