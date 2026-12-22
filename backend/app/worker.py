import logging
import signal
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from shutil import rmtree
from threading import Event, Thread
from time import monotonic
from uuid import uuid4

from sqlalchemy import and_, case, or_, select, update
from sqlalchemy.exc import SQLAlchemyError

from .classifier import Classifier
from .commands import control_line
from .config import Settings
from .db import connect, frames, inspections
from .inference import ImageDecodeError
from .masks import mask_directory, save_masks
from .registry import assigned_model, model_profile, sync_registry
from .segmenter import SegmentationModelError, Segmenter

logger = logging.getLogger(__name__)
READY_FILE = Path("/tmp/steelvision-worker-ready")


def claim(engine, settings):
    segmentation_pending = inspections.c.segmentation_status == "pending"
    stage_attempts = case((segmentation_pending, inspections.c.segmentation_attempts), else_=inspections.c.attempts)
    with engine.begin() as conn:
        now = datetime.now(UTC)
        expired = and_(inspections.c.status == "processing", inspections.c.lease_until <= now)
        conn.execute(update(inspections).where(expired, stage_attempts >= settings.max_attempts).values(
            status="failed", finished_at=now, lease_until=None, lease_token=None,
            error_code=case((segmentation_pending, "segmentation_failed"), else_="lease_expired"),
            segmentation_status=case((segmentation_pending, "failed"), else_=inspections.c.segmentation_status),
            segmentation_error_code=case((segmentation_pending, "lease_expired"),
                                         else_=inspections.c.segmentation_error_code),
        ))
        job = conn.execute(
            select(inspections, frames.c.path).join(frames)
            .where(or_(and_(inspections.c.status == "queued", inspections.c.available_at <= now), expired),
                   stage_attempts < settings.max_attempts)
            .order_by(inspections.c.available_at, inspections.c.id)
            .limit(1).with_for_update(of=inspections, skip_locked=True)
        ).mappings().one_or_none()
        if job is None:
            return None
        lease_token = uuid4()
        attempts = job["attempts"] + 1
        segmentation_attempts = job["segmentation_attempts"] + (job["segmentation_status"] == "pending")
        conn.execute(update(inspections).where(inspections.c.id == job["id"]).values(
            lease_token=lease_token, status="processing", attempts=attempts, started_at=now,
            lease_until=now + timedelta(seconds=settings.lease_seconds), error_code=None,
            segmentation_attempts=segmentation_attempts, segmentation_error_code=None,
        ))
    return {**job, "lease_token": lease_token, "attempts": attempts, "segmentation_attempts": segmentation_attempts}


def save_with_lease(engine, job, **values):
    with engine.begin() as conn:
        now = datetime.now(UTC)
        result = conn.execute(update(inspections).where(
            inspections.c.id == job["id"], inspections.c.status == "processing",
            inspections.c.lease_token == job["lease_token"], inspections.c.lease_until > now,
        ).values(**values))
    if not result.rowcount:
        logger.info("inspection=%s attempt=%s lease_lost", job["id"], job["attempts"])
    return bool(result.rowcount)


def finish(engine, job, **values):
    return save_with_lease(engine, job, lease_token=None, lease_until=None, **values)


def keep_segmentation_lease(engine, settings, job, done):
    lease = timedelta(seconds=settings.lease_seconds)
    while not done.wait(settings.lease_seconds / 3):
        try:
            if not save_with_lease(engine, job, lease_until=datetime.now(UTC) + lease):
                return
        except SQLAlchemyError as error:
            logger.warning("inspection=%s lease_renewal_error=%s", job["id"], type(error).__name__)


def fail_segmentation(engine, settings, job, code, *, retryable):
    now = datetime.now(UTC)
    attempts = job["segmentation_attempts"]
    if retryable and attempts < settings.max_attempts:
        values = {"status": "queued", "available_at": now + timedelta(seconds=2 ** (attempts - 1))}
    else:
        values = {"status": "failed", "segmentation_status": "failed",
                  "error_code": "segmentation_failed", "finished_at": now}
    if finish(engine, job, segmentation_error_code=code, **values):
        logger.warning("inspection=%s segmentation_status=%s attempt=%s error=%s",
                       job["id"], values["status"], attempts, code)


def segment(engine, settings, get_segmenter, job):
    done = Event()
    renewal = Thread(target=keep_segmentation_lease, args=(engine, settings, job, done), name="segmentation-lease")
    renewal.start()
    try:
        try:
            segmenter = get_segmenter(job["segmentation_model_version"])
            masks = segmenter.predict(settings.originals / job["path"], job["segmentation_threshold"])
        except (FileNotFoundError, ImageDecodeError) as error:
            code = "original_missing" if isinstance(error, FileNotFoundError) else "decode_failed"
            fail_segmentation(engine, settings, job, code, retryable=False)
            return
        except SegmentationModelError as error:
            logger.warning("inspection=%s segmentation_model_error=%s", job["id"], type(error.__cause__).__name__)
            fail_segmentation(engine, settings, job, "model_unavailable", retryable=True)
            return
        except Exception as error:
            logger.warning("inspection=%s segmentation_inference_error=%s", job["id"], type(error).__name__)
            fail_segmentation(engine, settings, job, "inference_failed", retryable=True)
            return

        artifact = job["lease_token"]
        directory = mask_directory(settings.masks, job["id"], artifact)
        try:
            layers = save_masks(directory, masks)
        except OSError as error:
            logger.warning("inspection=%s mask_storage_error=%s", job["id"], type(error).__name__)
            fail_segmentation(engine, settings, job, "mask_storage_failed", retryable=True)
            return
        # Only the lease holder publishes this attempt's files through the database.
        if finish(engine, job, status="completed", segmentation_status="completed",
                  mask_artifact=artifact, masks=layers, finished_at=datetime.now(UTC)):
            logger.info("inspection=%s segmentation_completed attempt=%s", job["id"], job["segmentation_attempts"])
        else:
            rmtree(directory, ignore_errors=True)
    finally:
        done.set()
        renewal.join()


def process(engine, settings, get_classifier, get_segmenter, job):
    if job["segmentation_status"] == "pending":
        segment(engine, settings, get_segmenter, job)
        return

    probability = None
    error_code = None
    retryable = False
    try:
        classifier = get_classifier(job["model_version"])
    except Exception as error:
        logger.warning("inspection=%s classifier_load_error=%s", job["id"], type(error).__name__)
        error_code = "assigned_model_unavailable"
        retryable = True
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
        if probability >= job["threshold"] and job["segmentation_model_version"] is not None:
            checkpoint = {
                "probability": probability, "classified_at": now,
                "segmentation_status": "pending", "segmentation_attempts": 1,
            }
            if save_with_lease(engine, job, lease_until=now + timedelta(seconds=settings.lease_seconds), **checkpoint):
                segment(engine, settings, get_segmenter, {**job, **checkpoint})
            return
        segmentation = "skipped_below_threshold" if probability < job["threshold"] else "unavailable"
        values = {"status": "completed", "probability": probability,
                  "segmentation_status": segmentation, "classified_at": now, "finished_at": now}
    elif retryable and job["attempts"] < settings.max_attempts:
        delay = timedelta(seconds=2 ** (job["attempts"] - 1))
        values = {"status": "queued", "error_code": error_code, "available_at": now + delay}
    else:
        values = {"status": "failed", "error_code": error_code, "finished_at": now}
    if finish(engine, job, **values):
        logger.info("inspection=%s status=%s attempt=%s error=%s",
                    job["id"], values["status"], job["attempts"], error_code)


def process_inspections(engine, settings, shutdown):
    @lru_cache(maxsize=2)
    def get_classifier(version):
        return Classifier(*assigned_model(settings, "classifier", version))

    @lru_cache(maxsize=2)
    def get_segmenter(version):
        path, digest = assigned_model(settings, "segmenter", version)
        if not path.is_file():
            raise SegmentationModelError("Assigned model file is missing")
        return Segmenter(path, digest)

    next_readiness_check = 0.0
    ready = False
    while not shutdown.is_set():
        try:
            if monotonic() >= next_readiness_check:
                next_readiness_check = monotonic() + 2
                with engine.connect() as conn:
                    active, _ = model_profile(conn, settings)
                try:
                    get_classifier(active[0])
                    ready = True
                except Exception as error:
                    ready = False
                    logger.warning("classification_model_unavailable: %s", type(error).__name__)
                    READY_FILE.unlink(missing_ok=True)
            job = claim(engine, settings)
            if ready:
                READY_FILE.touch()
            if job is None:
                shutdown.wait(0.25)
            else:
                process(engine, settings, get_classifier, get_segmenter, job)
        except SQLAlchemyError as error:
            logger.warning("inspection_database_error=%s", type(error).__name__)
            ready = False
            next_readiness_check = 0.0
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
    controllers.append(Thread(target=sync_registry, args=(engine, settings, shutdown), name="registry"))
    READY_FILE.unlink(missing_ok=True)
    for controller in controllers:
        controller.start()
    try:
        process_inspections(engine, settings, shutdown)
    finally:
        shutdown.set()
        for controller in controllers:
            controller.join()
        READY_FILE.unlink(missing_ok=True)
        engine.dispose()


if __name__ == "__main__":
    main()
