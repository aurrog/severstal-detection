import re
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import file_digest
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from typing import Annotated, BinaryIO
from uuid import UUID, uuid4

from anyio import to_thread
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from .audit import record_event
from .auth import assigned_lines, current_user, enforce_origin, lock_active_user, operator, require_operator
from .contracts import FrameAcknowledgement, FrameDetails, FrameView
from .db import ACTIVE_RUN, engineering_reviews, frames, inspections, runs, segmentation_requests
from .errors import ApiError
from .line_runs import access_for, internal, locked_line_run, mark_activated, operator_run, request_key
from .masks import mask_directory
from .registry import model_profile
from .reviews import ReviewInput, can_review, history

MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_BODY_BYTES = MAX_FILE_BYTES + 64 * 1024
FORMATS = {"JPEG": (".jpg", "image/jpeg"), "PNG": (".png", "image/png")}

router = APIRouter(prefix="/api")
FRAME_SOURCE = frames.join(inspections).outerjoin(runs)


class FrameMetadata(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    sheet_id: str | None = Field(default=None, min_length=1, max_length=80)
    batch_id: str | None = Field(default=None, min_length=1, max_length=80)
    captured_at: AwareDatetime | None = None


def upload_schema(line: bool = False):
    fields = {"file": {"type": "string", "format": "binary"}}
    required = ["file"]
    if line:
        fields["sequence_no"] = {"type": "integer", "minimum": 1}
        required.append("sequence_no")
    fields.update(FrameMetadata.model_json_schema()["properties"])
    return {"requestBody": {"required": True, "content": {"multipart/form-data": {
        "schema": {"type": "object", "properties": fields, "required": required},
    }}}}


@asynccontextmanager
async def upload_form(request: Request, *, line: bool = False):
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "multipart/form-data":
        raise ApiError(415, "expected_multipart")
    declared = request.headers.get("content-length")
    if declared is not None and int(declared) > MAX_BODY_BYTES:
        raise ApiError(413, "file_too_large")

    async def bounded_stream():
        received = 0
        async for chunk in request.stream():
            received += len(chunk)
            if received > MAX_BODY_BYTES:
                raise ApiError(413, "file_too_large")
            yield chunk

    try:
        form = await MultiPartParser(
            request.headers, bounded_stream(), max_files=1,
            max_fields=len(FrameMetadata.model_fields) + int(line), max_part_size=512,
        ).parse()
    except MultiPartException as error:
        raise ApiError(400, "invalid_multipart") from error

    try:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise ApiError(422, "file_required")
        if file.size is None or file.size > MAX_FILE_BYTES:
            raise ApiError(413, "file_too_large")
        sequence_no = None
        if line:
            value = form.get("sequence_no")
            if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", value):
                raise ApiError(422, "invalid_sequence_no")
            sequence_no = int(value)
            if sequence_no >= 2**63:
                raise ApiError(422, "invalid_sequence_no")
        fields = {}
        for field in FrameMetadata.model_fields:
            values = form.getlist(field)
            if values:
                if len(values) != 1 or not isinstance(values[0], str):
                    raise ApiError(422, "invalid_frame_metadata")
                fields[field] = values[0]
        try:
            metadata = FrameMetadata.model_validate(fields)
        except ValidationError as error:
            raise ApiError(422, "invalid_frame_metadata") from error
        yield file, sequence_no, metadata
    finally:
        await form.close()


@dataclass(frozen=True)
class ImageInfo:
    extension: str
    mime: str
    width: int
    height: int
    sha256: str


def inspect_image(file: BinaryIO, max_pixels: int) -> ImageInfo:
    try:
        with Image.open(file, formats=tuple(FORMATS)) as image:
            width, height = image.size
            if width * height > max_pixels:
                raise ApiError(413, "image_dimensions_too_large")
            extension, mime = FORMATS[image.format]
            image.verify()
        file.seek(0)
        with Image.open(file, formats=tuple(FORMATS)) as image:
            image.load()
    except Image.DecompressionBombError as error:
        raise ApiError(413, "image_dimensions_too_large") from error
    except (OSError, SyntaxError, ValueError) as error:
        raise ApiError(422, "invalid_image") from error
    file.seek(0)
    sha256 = file_digest(file, "sha256").hexdigest()
    file.seek(0)
    return ImageInfo(extension, mime, width, height, sha256)


def save_original(directory: Path, filename: str, file: BinaryIO) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / filename
    with NamedTemporaryFile(dir=directory, suffix=".part", delete=False) as temp:
        temp_path = Path(temp.name)
        try:
            copyfileobj(file, temp)
            temp.close()
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)
    return path


def register_frame(
    engine, settings, file: UploadFile, received_at: datetime, metadata: FrameMetadata, *,
    uploaded_by: UUID | None = None, key: str | None = None,
    run_id: UUID | None = None, line_id: str | None = None, sequence_no: int | None = None,
):
    info = inspect_image(file.file, settings.max_pixels)
    frame_id = uuid4()
    path = save_original(settings.originals, f"{frame_id}{info.extension}", file.file)
    metadata_values = metadata.model_dump()
    if run_id is None:
        same_request = and_(frames.c.uploaded_by == uploaded_by, frames.c.request_key == key)
    else:
        same_request = and_(frames.c.run_id == run_id, frames.c.sequence_no == sequence_no)

    created = False
    try:
        with engine.begin() as conn:
            if uploaded_by is not None:
                require_operator(lock_active_user(conn, uploaded_by))
            run = locked_line_run(conn, line_id, run_id) if run_id else None
            existing = conn.execute(select(frames).where(same_request)).mappings().one_or_none()
            if existing is None:
                if run is not None:
                    now = datetime.now(UTC)
                    if run["status"] not in ACTIVE_RUN or now >= run["finish_deadline"]:
                        raise ApiError(409, "run_closed")
                    if run["activation_dispatched_at"] is None:
                        raise ApiError(409, "activation_not_sent")
                    mark_activated(conn, run, now)
                created_id = conn.scalar(insert(frames).values(
                    id=frame_id, source="line" if run_id else "manual", run_id=run_id,
                    sequence_no=sequence_no, uploaded_by=uploaded_by, request_key=key,
                    received_at=received_at, path=path.name, mime=info.mime, size_bytes=file.size,
                    width=info.width, height=info.height, sha256=info.sha256, **metadata_values,
                ).on_conflict_do_nothing().returning(frames.c.id))
                if created_id is None:
                    existing = conn.execute(select(frames).where(same_request)).mappings().one()
                else:
                    now = datetime.now(UTC)
                    inspection_id = uuid4()
                    (classifier, threshold), (segmenter, mask_threshold) = model_profile(conn, settings)
                    conn.execute(inspections.insert().values(
                        id=inspection_id, frame_id=frame_id, status="queued",
                        model_version=classifier, threshold=threshold, segmentation_model_version=segmenter,
                        segmentation_threshold=mask_threshold if segmenter else None,
                        queued_at=now, available_at=now,
                    ))
                    created = True
            if existing is not None:
                if existing["sha256"] != info.sha256:
                    raise ApiError(409, "frame_payload_conflict")
                if any(existing[field] != value for field, value in metadata_values.items()):
                    raise ApiError(409, "frame_metadata_conflict")
                frame_id = existing["id"]
                inspection_id = conn.scalar(select(inspections.c.id).where(inspections.c.frame_id == frame_id))
    except ApiError:
        path.unlink(missing_ok=True)
        raise
    # The transaction outcome may be unknown after a database connection error.
    # In that case, retain the candidate until its references can be checked.
    if not created:
        path.unlink(missing_ok=True)
    return {"frame_id": frame_id, "inspection_id": inspection_id}, created


@router.post("/uploads", status_code=202, response_model=FrameAcknowledgement,
             dependencies=[Depends(enforce_origin)], openapi_extra=upload_schema())
async def upload(request: Request, user=Depends(operator), key: str = Depends(request_key)):
    received_at = datetime.now(UTC)
    async with upload_form(request) as (file, _, metadata):
        result, _ = await to_thread.run_sync(lambda: register_frame(
            request.app.state.engine, request.app.state.settings, file, received_at, metadata,
            uploaded_by=user["id"], key=key,
        ))
    return result


@internal.post("/{line_id}/runs/{run_id}/frames", status_code=201, response_model=FrameAcknowledgement,
               responses={200: {"model": FrameAcknowledgement, "description": "Previously accepted frame"}},
               openapi_extra=upload_schema(line=True))
async def receive(line_id: str, run_id: UUID, request: Request, response: Response):
    received_at = datetime.now(UTC)
    async with upload_form(request, line=True) as (file, sequence_no, metadata):
        result, created = await to_thread.run_sync(lambda: register_frame(
            request.app.state.engine, request.app.state.settings, file, received_at, metadata,
            line_id=line_id, run_id=run_id, sequence_no=sequence_no,
        ))
    if not created:
        response.status_code = 200
    return result


def frame_query():
    return select(
        frames, runs.c.line_id, inspections.c.id.label("inspection_id"),
        inspections.c.status.label("inspection_status"), inspections.c.model_version, inspections.c.threshold,
        inspections.c.probability, inspections.c.segmentation_status, inspections.c.attempts,
        inspections.c.segmentation_model_version, inspections.c.segmentation_threshold,
        inspections.c.segmentation_error_code, inspections.c.mask_artifact, inspections.c.masks,
        inspections.c.forced_segmentation_requested_at,
        inspections.c.error_code, inspections.c.queued_at, inspections.c.started_at,
        inspections.c.classified_at, inspections.c.finished_at,
    ).select_from(FRAME_SOURCE)


def frame_view(frame):
    frame_fields = ("source", "line_id", "run_id", "sequence_no", "mime", "size_bytes", "width", "height",
                    "received_at", "sheet_id", "batch_id", "captured_at")
    result_fields = ("inspection_id", "model_version", "threshold", "probability", "segmentation_status",
                     "segmentation_model_version", "segmentation_threshold", "segmentation_error_code",
                     "forced_segmentation_requested_at",
                     "attempts", "error_code", "queued_at", "started_at", "classified_at", "finished_at")
    masks = [
        {**mask, "url": f"/api/frames/{frame['id']}/masks/{mask['class_id']}"}
        for mask in frame["masks"] or []
    ]
    return {
        "frame_id": frame["id"],
        **{name: frame[name] for name in frame_fields},
        "inspection": {
            "status": frame["inspection_status"], "masks": masks, **{name: frame[name] for name in result_fields},
        },
    }


def frame_access(user_id, *, include_uploads=True):
    line_access = runs.c.line_id.in_(assigned_lines(user_id))
    return or_(frames.c.uploaded_by == user_id, line_access) if include_uploads else line_access


def readable_frame(conn, user_id, frame_id, *, lock=False):
    query = frame_query().where(frames.c.id == frame_id, frame_access(user_id))
    if lock:
        query = query.with_for_update(of=inspections)
    frame = conn.execute(query).mappings().one_or_none()
    if frame is None:
        raise ApiError(404, "frame_not_found")
    return frame


@router.get("/lines/{line_id}/queue", response_model=list[FrameView])
def list_line_queue(
    line_id: str, request: Request, user=Depends(current_user),
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    with request.app.state.engine.connect() as conn:
        access_for(conn, user["id"], line_id)
        rows = conn.execute(frame_query().where(
            runs.c.line_id == line_id, inspections.c.status.in_(("queued", "processing")),
        ).order_by(
            (inspections.c.status == "processing").desc(),
            inspections.c.available_at, inspections.c.id,
        ).limit(limit).offset(offset)).mappings()
        return [frame_view(row) for row in rows]


@router.get("/runs/{run_id}/frames", response_model=list[FrameView])
def list_run_frames(
    run_id: UUID, request: Request, user=Depends(current_user),
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    with request.app.state.engine.connect() as conn:
        operator_run(conn, user["id"], run_id)
        rows = conn.execute(frame_query().where(frames.c.run_id == run_id)
                            .order_by(frames.c.sequence_no).limit(limit).offset(offset)).mappings()
        return [frame_view(row) for row in rows]


@router.get("/uploads", response_model=list[FrameView])
def list_uploads(
    request: Request, user=Depends(current_user),
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    with request.app.state.engine.connect() as conn:
        rows = conn.execute(frame_query().where(frames.c.uploaded_by == user["id"])
                            .order_by(frames.c.received_at.desc(), frames.c.id).limit(limit).offset(offset)).mappings()
        return [frame_view(row) for row in rows]


def force_eligible(frame):
    return (
        frame["probability"] is not None
        and frame["inspection_status"] in ("completed", "failed")
        and frame["segmentation_status"] not in ("pending", "completed")
    )


def recommendation(frame):
    if frame["inspection_status"] in ("queued", "processing"):
        return "pending"
    probability = frame["probability"]
    if (frame["inspection_status"] == "failed" or probability is None
            or probability >= frame["threshold"] or any(mask["area_pixels"] for mask in frame["masks"] or [])):
        return "review"
    return "no_defect"


def frame_details(conn, frame, user, settings):
    _, (segmenter, _) = model_profile(conn, settings)
    return {
        **frame_view(frame),
        "can_force_segmentation": (
            user["can_force_segmentation"] and segmenter is not None and force_eligible(frame)
        ),
        "can_review": can_review(frame, user),
        "recommendation": recommendation(frame),
        "reviews": history(conn, frame["id"]),
    }


@router.get("/frames/{frame_id}", response_model=FrameDetails)
def get_frame(frame_id: UUID, request: Request, user=Depends(current_user)):
    with request.app.state.engine.connect() as conn:
        return frame_details(conn, readable_frame(conn, user["id"], frame_id), user, request.app.state.settings)


@router.put("/frames/{frame_id}/review", response_model=FrameDetails, dependencies=[Depends(enforce_origin)])
def review_frame(frame_id: UUID, body: ReviewInput, request: Request, user=Depends(current_user)):
    settings = request.app.state.settings
    with request.app.state.engine.begin() as conn:
        user = lock_active_user(conn, user["id"])
        if user["role"] != "engineer":
            raise ApiError(403, "engineer_required")
        frame = readable_frame(conn, user["id"], frame_id, lock=True)
        if not can_review(frame, user):
            raise ApiError(409, "review_unavailable")
        previous = conn.execute(select(engineering_reviews).where(engineering_reviews.c.frame_id == frame_id)
                                .order_by(engineering_reviews.c.revision.desc()).limit(1)).mappings().one_or_none()
        revision = previous["revision"] if previous else 0
        comment = body.comment or None
        if body.expected_revision != revision:
            if (previous and previous["reviewer_id"] == user["id"] and previous["decision"] == body.decision
                    and previous["comment"] == comment and revision == body.expected_revision + 1):
                return frame_details(conn, frame, user, settings)
            raise ApiError(409, "review_changed")
        conn.execute(engineering_reviews.insert().values(
            frame_id=frame_id, revision=revision + 1, reviewer_id=user["id"], decision=body.decision,
            comment=comment, created_at=datetime.now(UTC),
        ))
        record_event(conn, user["id"], "engineering_review", frame_id, revision=revision + 1, decision=body.decision,
                     previous=previous["decision"] if previous else None)
        return frame_details(conn, frame, user, settings)


@router.post("/frames/{frame_id}/segmentation", status_code=202, response_model=FrameDetails,
             dependencies=[Depends(enforce_origin)])
def force_segmentation(frame_id: UUID, request: Request, user=Depends(operator), key: str = Depends(request_key)):
    settings = request.app.state.settings
    with request.app.state.engine.begin() as conn:
        user = require_operator(lock_active_user(conn, user["id"]))
        if not user["can_force_segmentation"]:
            raise ApiError(403, "force_segmentation_forbidden")
        frame = readable_frame(conn, user["id"], frame_id, lock=True)
        inspection_id = frame["inspection_id"]
        now = datetime.now(UTC)
        registration = conn.scalar(insert(segmentation_requests).values(
            user_id=user["id"], request_key=key, inspection_id=inspection_id, requested_at=now,
        ).on_conflict_do_nothing().returning(segmentation_requests.c.inspection_id))
        if registration is None:
            prior = conn.scalar(select(segmentation_requests.c.inspection_id).where(
                segmentation_requests.c.user_id == user["id"], segmentation_requests.c.request_key == key,
            ))
            if prior != inspection_id:
                raise ApiError(409, "idempotency_conflict")
            return frame_details(conn, frame, user, settings)
        if frame["segmentation_status"] in ("pending", "completed"):
            return frame_details(conn, frame, user, settings)
        if not force_eligible(frame):
            raise ApiError(409, "classification_not_ready")
        _, (version, threshold) = model_profile(conn, settings)
        if version is None:
            raise ApiError(503, "segmenter_unavailable")
        conn.execute(update(inspections).where(inspections.c.id == inspection_id).values(
            status="queued", segmentation_status="pending", segmentation_attempts=0,
            segmentation_model_version=version, segmentation_threshold=threshold, forced_segmentation_requested_at=now,
            available_at=now, finished_at=None, error_code=None, segmentation_error_code=None,
        ))
        record_event(conn, user["id"], "segmentation_requested", frame_id, model_version=version)
        return frame_details(conn, readable_frame(conn, user["id"], frame_id), user, settings)


@router.get("/frames/{frame_id}/image")
def original(frame_id: UUID, request: Request, user=Depends(current_user)):
    with request.app.state.engine.connect() as conn:
        frame = readable_frame(conn, user["id"], frame_id)
    path = request.app.state.settings.originals / frame["path"]
    if not path.is_file():
        raise ApiError(503, "original_unavailable")
    return FileResponse(path, media_type=frame["mime"], headers={"Cache-Control": "private, no-store"})


@router.get(
    "/frames/{frame_id}/masks/{class_id}",
    response_class=FileResponse,
    responses={200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}}},
)
def frame_mask(frame_id: UUID, class_id: int, request: Request, user=Depends(current_user)):
    with request.app.state.engine.connect() as conn:
        frame = readable_frame(conn, user["id"], frame_id)
    if frame["mask_artifact"] is None or not any(mask["class_id"] == class_id for mask in frame["masks"]):
        raise ApiError(404, "mask_not_found")
    directory = mask_directory(request.app.state.settings.masks, frame["inspection_id"], frame["mask_artifact"])
    path = directory / f"{class_id}.png"
    if not path.is_file():
        raise ApiError(503, "mask_unavailable")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, no-store"})
