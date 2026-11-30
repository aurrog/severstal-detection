import logging
import signal
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Thread
from uuid import uuid4

from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import SQLAlchemyError

from .classifier import Classifier, ImageDecodeError
from .commands import control_line
from .config import Settings
from .db import connect, frames, inspections

logger = logging.getLogger(__name__)
READY_FILE = Path("/tmp/steelvision-worker-ready")


def claim(engine, settings):
    with engine.begin() as conn:
        now = datetime.now(UTC)
        expired = and_(inspections.c.status == "processing", inspections.c.lease_until <= now)
        conn.execute(update(inspections).where(expired, inspections.c.attempts >= settings.max_attempts).values(
            status="failed", error_code="lease_expired", finished_at=now, lease_until=None, lease_token=None,
        ))
        job = conn.execute(
            select(inspections, frames.c.path).join(frames)
            .where(or_(and_(inspections.c.status == "queued", inspections.c.available_at <= now), expired),
                   inspections.c.attempts < settings.max_attempts)
            .order_by(inspections.c.available_at, inspections.c.id)
            .limit(1).with_for_update(of=inspections, skip_locked=True)
        ).mappings().one_or_none()
        if job is None:
            return None
        lease_token = uuid4()
        attempts = job["attempts"] + 1
        conn.execute(update(inspections).where(inspections.c.id == job["id"]).values(
            lease_token=lease_token, status="processing", attempts=attempts, started_at=now,
            lease_until=now + timedelta(seconds=settings.lease_seconds), error_code=None,
        ))
    return {**job, "lease_token": lease_token, "attempts": attempts}


def finish(engine, job, **values):
    with engine.begin() as conn:
        now = datetime.now(UTC)
        result = conn.execute(update(inspections).where(
            inspections.c.id == job["id"], inspections.c.status == "processing",
            inspections.c.lease_token == job["lease_token"], inspections.c.lease_until > now,
        ).values(lease_token=None, lease_until=None, **values))
    if not result.rowcount:
        logger.info("inspection=%s attempt=%s lease_lost", job["id"], job["attempts"])
    return bool(result.rowcount)


def process(engine, settings, classifier, job):
    probability = None
    error_code = None
    retryable = False
    if job["model_version"] != settings.model_version:
        error_code = "assigned_model_unavailable"
    else:
        try:
            probability = classifier.predict(settings.originals / job["path"])
        except FileNotFoundError:
            error_code = "original_missing"
        except ImageDecodeError:
            error_code = "decode_failed"
        except Exception as error:
            logger.warning("inspection=%s inference_error=%s", job["id"], type(error).__name__)
            error_code = "inference_failed"
            retryable = True

    now = datetime.now(UTC)
    if error_code is None:
        segmentation = "unavailable" if probability >= job["threshold"] else "skipped_below_threshold"
        values = {"status": "completed", "probability": probability,
                  "segmentation_status": segmentation, "finished_at": now}
    elif retryable and job["attempts"] < settings.max_attempts:
        delay = timedelta(seconds=2 ** (job["attempts"] - 1))
        values = {"status": "queued", "error_code": error_code, "available_at": now + delay}
    else:
        values = {"status": "failed", "error_code": error_code, "finished_at": now}
    if finish(engine, job, **values):
        logger.info("inspection=%s status=%s attempt=%s error=%s",
                    job["id"], values["status"], job["attempts"], error_code)


def classify(engine, settings, shutdown):
    classifier = None
    while not shutdown.is_set():
        if classifier is None:
            try:
                classifier = Classifier(settings.model_path, settings.model_sha256)
            except Exception as error:
                logger.warning("classification_model_unavailable: %s", error)
                shutdown.wait(3)
                continue
            logger.info("classification_model_ready version=%s", settings.model_version)
        try:
            job = claim(engine, settings)
            READY_FILE.touch()
            if job is None:
                shutdown.wait(0.25)
            else:
                process(engine, settings, classifier, job)
        except SQLAlchemyError as error:
            logger.warning("inspection_database_error=%s", type(error).__name__)
            READY_FILE.unlink(missing_ok=True)
            shutdown.wait(1)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings.from_env()
    engine = connect(settings.database_url)
    shutdown = Event()

    def stop(*_):
        shutdown.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    controllers = [
        Thread(target=control_line, args=(engine, settings, line_id, shutdown), name=line_id)
        for line_id in settings.lines
    ]
    READY_FILE.unlink(missing_ok=True)
    for controller in controllers:
        controller.start()
    try:
        classify(engine, settings, shutdown)
    finally:
        shutdown.set()
        for controller in controllers:
            controller.join()
        READY_FILE.unlink(missing_ok=True)
        engine.dispose()


if __name__ == "__main__":
    main()
