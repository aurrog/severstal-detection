import asyncio
import logging
import math
import os
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from secrets import compare_digest
from typing import Annotated, BinaryIO
from uuid import UUID

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException

from . import FORMATS
from .protocol import Activation, WorkEnded

logger = logging.getLogger("uvicorn.error")


def positive_setting(name: str, default: str) -> float:
    value = float(os.getenv(name, default))
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return value


@dataclass(frozen=True)
class Settings:
    line_id: str
    api_url: str
    command_token: str
    callback_token: str
    images: Path
    interval: float = 2.5
    request_timeout: float = 2
    delivery_grace: float = 6

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            line_id=os.environ["LINE_ID"],
            api_url=os.environ["LINE_API_URL"],
            command_token=os.environ["LINE_COMMAND_TOKEN"],
            callback_token=os.environ["LINE_CALLBACK_TOKEN"],
            images=Path(os.environ["LINE_IMAGES_DIR"]),
            interval=positive_setting("LINE_INTERVAL_SECONDS", "2.5"),
            request_timeout=positive_setting("LINE_REQUEST_TIMEOUT_SECONDS", "2"),
            delivery_grace=positive_setting("LINE_DELIVERY_GRACE_SECONDS", "6"),
        )


@dataclass
class ActiveRun:
    id: UUID
    command: Activation
    ends_at: float
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    stop_at: float | None = None

    @property
    def generation_end(self) -> float:
        return self.ends_at if self.stop_at is None else min(self.stop_at, self.ends_at)


class ProductionLine:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.settings = settings
        self.client = client
        self.files = sorted(
            path for path in settings.images.iterdir()
            if path.is_file() and path.suffix.lower() in FORMATS
        )
        if not self.files:
            raise ValueError(f"No JPEG or PNG images in {settings.images}")
        self.lock = asyncio.Lock()
        self.active: ActiveRun | None = None
        self.recent: dict[UUID, Activation] = {}
        self.tasks: set[asyncio.Task] = set()
        self.next_file = 0

    async def activate(self, run_id: UUID, command: Activation) -> None:
        async with self.lock:
            now = datetime.now(UTC)
            self.recent = {
                key: value for key, value in self.recent.items() if value.accept_until > now
            }
            previous = self.recent.get(run_id)
            if self.active and self.active.id == run_id:
                previous = self.active.command
            if previous is not None:
                if previous != command:
                    raise HTTPException(409, detail="activation_conflict")
                return
            if command.accept_until <= now:
                raise HTTPException(409, detail="activation_expired")
            if self.active is not None:
                raise HTTPException(409, detail="line_busy")

            run = ActiveRun(run_id, command, asyncio.get_running_loop().time() + command.duration_seconds)
            self.active = run
            self.recent[run_id] = command
            task = asyncio.create_task(self.process(run))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)

    async def deactivate(self, run_id: UUID) -> None:
        async with self.lock:
            run = self.active
            if run and run.id == run_id and not run.stop.is_set():
                run.stop_at = asyncio.get_running_loop().time()
                run.stop.set()

    async def process(self, run: ActiveRun) -> None:
        prepared = confirmed = 0
        reason = "duration_elapsed"
        clock = asyncio.get_running_loop().time
        try:
            while not run.stop.is_set() and clock() < run.ends_at:
                cadence_started = clock()
                path = self.files[self.next_file]
                self.next_file = (self.next_file + 1) % len(self.files)
                prepared += 1
                try:
                    with path.open("rb") as image:
                        sent = await self.deliver(
                            run, "frames", lambda: run.generation_end + self.settings.delivery_grace,
                            path=path, image=image, sequence_no=prepared,
                        )
                    confirmed += int(sent)
                except OSError as error:
                    logger.warning("line=%s run=%s frame=%s read_error=%s",
                                   self.settings.line_id, run.id, prepared, type(error).__name__)

                delay = min(cadence_started + self.settings.interval, run.ends_at) - clock()
                if delay > 0:
                    try:
                        await asyncio.wait_for(run.stop.wait(), timeout=delay)
                    except TimeoutError:
                        pass

            if run.stop_at is not None and run.stop_at < run.ends_at:
                reason = "stop_requested"
        except Exception:
            logger.exception("line=%s run=%s unexpected_error", self.settings.line_id, run.id)
            reason = "line_error"
        finally:
            async with self.lock:
                if self.active is run:
                    self.active = None

        event = WorkEnded(
            reason=reason, prepared=prepared, confirmed=confirmed, unconfirmed=prepared - confirmed
        )
        event_deadline = clock() + self.settings.delivery_grace
        sent = await self.deliver(run, "events", lambda: event_deadline, payload=event.model_dump())
        logger.info("line=%s run=%s reason=%s confirmed=%s unconfirmed=%s event_delivered=%s",
                    self.settings.line_id, run.id, reason, confirmed, event.unconfirmed, sent)

    async def deliver(
        self, run: ActiveRun, endpoint: str, deadline: Callable[[], float], *,
        path: Path | None = None,
        image: BinaryIO | None = None, sequence_no: int | None = None,
        payload: dict | None = None,
    ) -> bool:
        clock = asyncio.get_running_loop().time
        url = f"/internal/lines/{self.settings.line_id}/runs/{run.id}/{endpoint}"
        while True:
            time_left = deadline() - clock()
            if time_left <= 0:
                return False
            try:
                async with asyncio.timeout(min(self.settings.request_timeout, time_left)):
                    if image is not None and path is not None:
                        image.seek(0)
                        response = await self.client.post(
                            url, files={"file": (path.name, image, FORMATS[path.suffix.lower()])},
                            data={"sequence_no": str(sequence_no)},
                        )
                    else:
                        response = await self.client.post(url, json=payload)
                if response.status_code in {200, 201}:
                    return True
                if response.status_code < 500 and response.status_code not in {408, 429}:
                    logger.warning("line=%s run=%s endpoint=%s response=%s",
                                   self.settings.line_id, run.id, endpoint, response.status_code)
                    return False
            except (TimeoutError, httpx.TransportError):
                pass
            await asyncio.sleep(min(0.2, max(0, deadline() - clock())))

    async def close(self) -> None:
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with httpx.AsyncClient(
            base_url=settings.api_url,
            headers={"Authorization": f"Bearer {settings.callback_token}"},
        ) as client:
            app.state.line = ProductionLine(settings, client)
            try:
                yield
            finally:
                await app.state.line.close()

    app = FastAPI(title=f"SteelVision line {settings.line_id}", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)

    def authenticate(authorization: Annotated[str | None, Header()] = None) -> None:
        expected = f"Bearer {settings.command_token}".encode()
        if not compare_digest((authorization or "").encode(), expected):
            raise HTTPException(401, detail="invalid_service_credentials")

    @app.get("/health")
    async def health():
        return {"line_id": settings.line_id, "ready": True}

    @app.post("/internal/runs/{run_id}/activate", dependencies=[Depends(authenticate)])
    async def activate(run_id: UUID, command: Activation):
        await app.state.line.activate(run_id, command)
        return {"run_id": run_id, "accepted": True}

    @app.post("/internal/runs/{run_id}/deactivate", dependencies=[Depends(authenticate)])
    async def deactivate(run_id: UUID):
        await app.state.line.deactivate(run_id)
        return {"run_id": run_id, "accepted": True}

    return app
