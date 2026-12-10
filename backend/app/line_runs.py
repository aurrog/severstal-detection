import re
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, select, update
from sqlalchemy.dialects.postgresql import insert

from line_simulator.protocol import WorkEnded

from .auth import authenticate_line, current_user, enforce_origin, lock_active_user, operator, require_operator
from .audit import record_event
from .contracts import LineView, RunAcknowledgement, RunDetails, RunView
from .db import ACTIVE_RUN, frames, inspections, lines, runs, user_line_access
from .errors import ApiError

router = APIRouter(prefix="/api")
internal = APIRouter(prefix="/internal/lines", dependencies=[Depends(authenticate_line)])


class StartRun(BaseModel):
    duration_seconds: int | None = Field(default=None, strict=True, ge=1)


def request_key(value: Annotated[str | None, Header(alias="Idempotency-Key")] = None) -> str:
    if value is None or not re.fullmatch(r"[!-~]{1,128}", value):
        raise ApiError(400, "invalid_idempotency_key")
    return value


def access_for(conn, user_id, line_id: str) -> None:
    access = conn.scalar(select(user_line_access.c.line_id).where(
        user_line_access.c.user_id == user_id, user_line_access.c.line_id == line_id,
    ))
    if access is None:
        raise ApiError(404, "line_not_found")


def operator_run(conn, user_id, run_id: UUID, *, lock: bool = False):
    query = select(runs).join(user_line_access, and_(
        user_line_access.c.line_id == runs.c.line_id, user_line_access.c.user_id == user_id,
    )).where(runs.c.id == run_id)
    if lock:
        query = query.with_for_update(of=runs)
    run = conn.execute(query).mappings().one_or_none()
    if run is None:
        raise ApiError(404, "run_not_found")
    return run


def locked_line_run(conn, line_id: str, run_id: UUID):
    run = conn.execute(
        select(runs).where(runs.c.id == run_id, runs.c.line_id == line_id).with_for_update()
    ).mappings().one_or_none()
    if run is None:
        raise ApiError(404, "run_not_found")
    return run


def mark_activated(conn, run, now: datetime) -> None:
    if run["status"] in ACTIVE_RUN and run["activated_at"] is None and now < run["finish_deadline"]:
        status = "running" if run["status"] == "starting" else run["status"]
        conn.execute(update(runs).where(runs.c.id == run["id"]).values(activated_at=now, status=status))


def public_run(run, user) -> dict:
    keys = ("line_id", "status", "duration_seconds", "created_at", "activated_at", "ended_at", "reason", "end_event")
    return {
        "run_id": run["id"],
        **{key: run[key] for key in keys},
        "can_stop": (user["role"] == "operator" and run["initiator_id"] == user["id"]
                     and run["status"] in ("starting", "running")),
    }


@router.get("/lines", response_model=list[LineView])
def get_lines(request: Request, user=Depends(current_user)):
    settings = request.app.state.settings
    with request.app.state.engine.connect() as conn:
        allowed = conn.execute(select(lines).join(user_line_access).where(
            user_line_access.c.user_id == user["id"],
        ).order_by(lines.c.id)).mappings().all()
        active = conn.execute(select(runs).join(user_line_access, runs.c.line_id == user_line_access.c.line_id)
                              .where(user_line_access.c.user_id == user["id"], runs.c.status.in_(ACTIVE_RUN))
                              ).mappings().all()
    by_line = {run["line_id"]: public_run(run, user) for run in active}
    return [{
        "line_id": line["id"],
        "name": line["name"],
        "active_run": by_line.get(line["id"]),
        "default_duration_seconds": settings.default_duration,
        "max_duration_seconds": settings.max_duration,
    } for line in allowed]


@router.get("/lines/{line_id}/runs", response_model=list[RunView])
def list_runs(
    line_id: str, request: Request, user=Depends(current_user),
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    with request.app.state.engine.connect() as conn:
        access_for(conn, user["id"], line_id)
        rows = conn.execute(select(runs).where(runs.c.line_id == line_id)
                            .order_by(runs.c.created_at.desc(), runs.c.id).limit(limit).offset(offset)).mappings()
        return [public_run(row, user) for row in rows]


@router.post("/lines/{line_id}/runs", status_code=202, response_model=RunView, dependencies=[Depends(enforce_origin)])
def start_run(
    line_id: str, request: Request, body: StartRun | None = None,
    user=Depends(operator), key: str = Depends(request_key),
):
    settings = request.app.state.settings
    seconds = body.duration_seconds if body and body.duration_seconds is not None else settings.default_duration
    if seconds > settings.max_duration:
        raise ApiError(422, "duration_out_of_range")

    with request.app.state.engine.begin() as conn:
        user = require_operator(lock_active_user(conn, user["id"]))
        access_for(conn, user["id"], line_id)
        now = datetime.now(UTC)
        accept_until = now + timedelta(seconds=settings.activation_window)
        finish_deadline = accept_until + timedelta(seconds=seconds + 2 * settings.delivery_grace + 1)
        run = conn.execute(insert(runs).values(
            id=uuid4(), line_id=line_id, initiator_id=user["id"], request_key=key, duration_seconds=seconds,
            status="starting", created_at=now, accept_until=accept_until, finish_deadline=finish_deadline,
        ).on_conflict_do_nothing().returning(runs)).mappings().one_or_none()
        if run is None:
            run = conn.execute(select(runs).where(
                runs.c.initiator_id == user["id"], runs.c.request_key == key
            )).mappings().one_or_none()
            if run is None:
                raise ApiError(409, "line_busy")
            if run["line_id"] != line_id or run["duration_seconds"] != seconds:
                raise ApiError(409, "idempotency_conflict")
        else:
            record_event(conn, user["id"], "line_started", run["id"], line_id=line_id, duration_seconds=seconds)
        return public_run(run, user)


@router.get("/runs/{run_id}", response_model=RunDetails)
def get_run(run_id: UUID, request: Request, user=Depends(current_user)):
    with request.app.state.engine.connect() as conn:
        run = operator_run(conn, user["id"], run_id)
        grouped = dict(conn.execute(select(inspections.c.status, func.count())
                       .select_from(frames.join(inspections)).where(frames.c.run_id == run_id)
                       .group_by(inspections.c.status)).tuples().all())
    counts = {stage: grouped.get(stage, 0) for stage in ("queued", "processing", "completed", "failed")}
    return {**public_run(run, user), "counts": {"received": sum(counts.values()), **counts}}


@router.post("/runs/{run_id}/stop", status_code=202, response_model=RunView, dependencies=[Depends(enforce_origin)])
def stop_run(run_id: UUID, request: Request, user=Depends(operator)):
    with request.app.state.engine.begin() as conn:
        user = require_operator(lock_active_user(conn, user["id"]))
        run = operator_run(conn, user["id"], run_id, lock=True)
        if run["initiator_id"] != user["id"]:
            raise ApiError(403, "only_initiator_can_stop")
        if run["stop_requested_at"] is not None:
            return public_run(run, user)
        if run["status"] not in ACTIVE_RUN:
            raise ApiError(409, "run_closed")
        now = datetime.now(UTC)
        values = {"status": "stopping", "stop_requested_at": now}
        if run["activation_dispatched_at"] is None:
            values.update(status="stopped", ended_at=now, reason="stopped_before_activation")
        run = conn.execute(update(runs).where(runs.c.id == run_id).values(**values)
                           .returning(runs)).mappings().one()
        record_event(conn, user["id"], "line_stop_requested", run_id, line_id=run["line_id"])
    return public_run(run, user)


@internal.post("/{line_id}/runs/{run_id}/events", response_model=RunAcknowledgement)
def work_ended(line_id: str, run_id: UUID, event: WorkEnded, request: Request):
    payload = event.model_dump()
    with request.app.state.engine.begin() as conn:
        run = locked_line_run(conn, line_id, run_id)
        now = datetime.now(UTC)
        if run["end_event"] is not None:
            if run["end_event"] != payload:
                raise ApiError(409, "end_event_conflict")
            return {"run_id": run_id, "status": run["status"]}
        if run["status"] not in ACTIVE_RUN or now >= run["finish_deadline"]:
            return {"run_id": run_id, "status": run["status"]}
        if run["activation_dispatched_at"] is None:
            raise ApiError(409, "activation_not_sent")

        status = {"duration_elapsed": "completed", "stop_requested": "stopped", "line_error": "failed"}[event.reason]
        conn.execute(update(runs).where(runs.c.id == run_id).values(
            status=status, reason=event.reason, end_event=payload, ended_at=now,
            activated_at=run["activated_at"] or now,
        ))
    return {"run_id": run_id, "status": status}
