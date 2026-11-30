import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError

from line_simulator.protocol import Activation

from .db import ACTIVE_RUN, runs
from .line_runs import mark_activated

logger = logging.getLogger(__name__)


def take_command(engine, settings, line_id: str):
    with engine.begin() as conn:
        now = datetime.now(UTC)
        conn.execute(update(runs).where(
            runs.c.line_id == line_id, runs.c.status == "starting",
            runs.c.activation_dispatched_at.is_(None), runs.c.accept_until <= now,
        ).values(status="timed_out", ended_at=now, reason="activation_not_dispatched"))
        conn.execute(update(runs).where(
            runs.c.line_id == line_id, runs.c.status.in_(ACTIVE_RUN), runs.c.finish_deadline <= now,
        ).values(status="timed_out", ended_at=now, reason="line_confirmation_timeout"))

        run = conn.execute(select(runs).where(
            runs.c.line_id == line_id, runs.c.status.in_(("starting", "stopping")),
        ).with_for_update(skip_locked=True)).mappings().one_or_none()
        if run is None:
            return None
        if run["status"] == "starting":
            if run["activation_dispatched_at"] is not None:
                return None
            conn.execute(update(runs).where(runs.c.id == run["id"]).values(activation_dispatched_at=now))
            payload = Activation(duration_seconds=run["duration_seconds"], accept_until=run["accept_until"])
            return run["id"], "activate", payload.model_dump(mode="json")

        if run["activated_at"] is None and now < run["accept_until"]:
            return None
        if run["deactivate_acked_at"] is not None:
            return None
        if run["deactivate_retry_at"] is not None and run["deactivate_retry_at"] > now:
            return None
        conn.execute(update(runs).where(runs.c.id == run["id"]).values(
            deactivate_retry_at=now + timedelta(seconds=settings.command_timeout + 0.5),
        ))
        return run["id"], "deactivate", None


def record_response(engine, run_id: UUID, command: str, status_code: int):
    success = 200 <= status_code < 300
    if command == "deactivate":
        if success:
            with engine.begin() as conn:
                conn.execute(update(runs).where(runs.c.id == run_id).values(
                    deactivate_acked_at=datetime.now(UTC),
                ))
        return

    with engine.begin() as conn:
        run = conn.execute(select(runs).where(runs.c.id == run_id).with_for_update()).mappings().one()
        now = datetime.now(UTC)
        if success:
            mark_activated(conn, run, now)
        elif (
            400 <= status_code < 500 and status_code not in (408, 429)
            and run["status"] in ACTIVE_RUN and run["activated_at"] is None and now < run["finish_deadline"]
        ):
            conn.execute(update(runs).where(runs.c.id == run_id).values(
                status="failed", ended_at=now, reason="activation_rejected",
            ))


def control_line(engine, settings, line_id: str, shutdown):
    config = settings.lines[line_id]
    with httpx.Client(
        base_url=config.url, timeout=settings.command_timeout,
        headers={"Authorization": f"Bearer {config.command_token}"}, trust_env=False,
    ) as client:
        while not shutdown.is_set():
            try:
                command = take_command(engine, settings, line_id)
                if command is not None:
                    run_id, name, payload = command
                    try:
                        response = client.post(f"/internal/runs/{run_id}/{name}", json=payload)
                    except httpx.TransportError as error:
                        logger.warning("line=%s run=%s command=%s transport=%s",
                                       line_id, run_id, name, type(error).__name__)
                    else:
                        logger.info("line=%s run=%s command=%s http_status=%s",
                                    line_id, run_id, name, response.status_code)
                        record_response(engine, run_id, name, response.status_code)
            except SQLAlchemyError as error:
                logger.warning("line=%s command_database_error=%s", line_id, type(error).__name__)
                shutdown.wait(1)
            shutdown.wait(0.25)
