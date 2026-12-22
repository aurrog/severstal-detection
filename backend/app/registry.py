import json
import logging
import re
import sys
from argparse import ArgumentParser
from datetime import UTC, datetime
from hashlib import file_digest
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile

import httpx
from sqlalchemy import select, update

from .audit import record_event
from .classifier import Classifier
from .config import Settings
from .db import audit_events, connect, model_slots, model_versions
from .segmenter import Segmenter

logger = logging.getLogger(__name__)
KINDS = ("classifier", "segmenter")
NAMES = {kind: f"steelvision-{kind}" for kind in KINDS}
EXPERIMENT = "steelvision-audit"
MAX_MODEL_BYTES = 128 * 1024 * 1024


def model_profile(conn, settings):
    rows = conn.execute(select(model_versions).join(model_slots, model_slots.c.active_version == model_versions.c.id))
    active = {row.kind: (row.id, row.threshold) for row in rows}
    return (
        active.get("classifier", (settings.model_version, settings.threshold)),
        active.get("segmenter", (settings.segmentation_model_version, settings.segmentation_threshold)),
    )


def stored_model(settings, kind, digest) -> Path:
    return settings.model_store / f"{kind}-{digest}.onnx"


def assigned_model(settings, kind, version):
    if version is None:
        raise FileNotFoundError("No version assigned")
    _, _, digest = version.rpartition(":")
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("Invalid model version")
    path = stored_model(settings, kind, digest)
    if not path.is_file():
        fallback = {
            "classifier": (settings.model_sha256, settings.model_path),
            "segmenter": (settings.segmentation_model_sha256, settings.segmentation_model_path),
        }[kind]
        if digest == fallback[0]:
            path = fallback[1]
    return path, digest


class Registry:
    def __init__(self, client: httpx.Client):
        self.client = client

    def call(self, method, path, *, missing=False, exists=False, **kwargs):
        response = self.client.request(method, f"/api/2.0/mlflow/{path}", **kwargs)
        payload = response.json()
        if missing and payload.get("error_code") == "RESOURCE_DOES_NOT_EXIST":
            return None
        if exists and payload.get("error_code") == "RESOURCE_ALREADY_EXISTS":
            return None
        response.raise_for_status()
        return payload

    def register(self, kind, path, digest, threshold):
        name = NAMES[kind]
        self.call("POST", "registered-models/create", exists=True, json={"name": name})
        versions = self.call("GET", "model-versions/search", params={
            "filter": f"name = '{name}' AND tags.sha256 = '{digest}'",
        }).get("model_versions", [])
        if versions:
            return str(versions[0]["version"])
        result = self.call("POST", "model-versions/create", json={
            "name": name, "source": f"mlflow-artifacts:/registered-models/{path.name}",
            "tags": [{"key": "sha256", "value": digest}, {"key": "threshold", "value": str(threshold)},
                     {"key": "format", "value": "onnx"}],
        })
        return str(result["model_version"]["version"])

    def alias(self, kind, version):
        self.call("POST", "registered-models/alias", json={
            "name": NAMES[kind], "alias": "active", "version": version,
        })

    def experiment(self):
        experiment = self.call("GET", "experiments/get-by-name", missing=True,
                               params={"experiment_name": EXPERIMENT})
        if experiment is None:
            created = self.call("POST", "experiments/create", exists=True, json={"name": EXPERIMENT})
            if created is not None:
                return created["experiment_id"]
            experiment = self.call("GET", "experiments/get-by-name", params={"experiment_name": EXPERIMENT})
        return experiment["experiment"]["experiment_id"]

    def audit(self, experiment_id, event):
        event_id = str(event["id"])
        runs = self.call("POST", "runs/search", json={
            "experiment_ids": [experiment_id], "filter": f"tags.`steelvision.event_id` = '{event_id}'",
        }).get("runs", [])
        timestamp = int(event["occurred_at"].timestamp() * 1000)
        if runs:
            run_id = runs[0]["info"]["run_id"]
        else:
            tags = {
                "event_id": event_id, "action": event["action"], "subject": event["subject"],
                "actor_id": str(event["actor_id"]) if event["actor_id"] else "system",
                "details": json.dumps(event["details"], ensure_ascii=False),
            }
            run = self.call("POST", "runs/create", json={
                "experiment_id": experiment_id, "run_name": event["action"], "start_time": timestamp,
                "tags": [{"key": f"steelvision.{key}", "value": value} for key, value in tags.items()],
            })
            run_id = run["run"]["info"]["run_id"]
        self.call("POST", "runs/update", json={"run_id": run_id, "status": "FINISHED", "end_time": timestamp})
        return run_id


def validate_model(kind, path, digest):
    if kind == "classifier":
        Classifier(path, digest)
    else:
        _ = Segmenter(path, digest).session


def register_version(engine, settings, registry, kind, source, threshold, *, baseline_id=None):
    if not 0 < threshold < 1:
        raise ValueError("Threshold must be between 0 and 1")
    if not 0 < source.stat().st_size <= MAX_MODEL_BYTES:
        raise ValueError("ONNX file must be between 1 byte and 128 MiB")
    with source.open("rb") as handle:
        digest = file_digest(handle, "sha256").hexdigest()
    if baseline_id is not None and not baseline_id.endswith(f":{digest}"):
        raise ValueError("Configured baseline model hash does not match")

    with engine.begin() as conn:
        active = conn.execute(select(model_slots).where(model_slots.c.kind == kind)
                              .with_for_update()).mappings().one()
        existing = conn.execute(select(model_versions).where(
            model_versions.c.kind == kind, model_versions.c.sha256 == digest,
        )).mappings().one_or_none()
        if existing is not None:
            if baseline_id is None and existing["threshold"] != threshold:
                raise ValueError("This MLflow model version already has a different threshold")
            return existing["id"]
        target = stored_model(settings, kind, digest)
        validate_model(kind, source, digest)
        with NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as handle:
            temp = Path(handle.name)
            try:
                with source.open("rb") as original:
                    copyfileobj(original, handle)
                handle.close()
                with temp.open("rb") as copied:
                    if file_digest(copied, "sha256").hexdigest() != digest:
                        raise ValueError("ONNX file changed during registration")
                temp.replace(target)
            finally:
                temp.unlink(missing_ok=True)
        version = registry.register(kind, target, digest, threshold)
        model_id = baseline_id or f"{kind}:{digest}"
        conn.execute(model_versions.insert().values(
            id=model_id, kind=kind, sha256=digest, threshold=threshold, registry_version=version,
            created_at=datetime.now(UTC),
        ))
        record_event(conn, None, "model_registered", model_id, kind=kind, registry_version=version, threshold=threshold)
        if baseline_id is not None and active["active_version"] is None:
            conn.execute(update(model_slots).where(model_slots.c.kind == kind).values(active_version=model_id))
            record_event(conn, None, "model_activated", kind, previous=None, version=model_id, registry_version=version)
    return model_id


def bootstrap(engine, settings, registry):
    for kind, path, version, threshold in (
        ("classifier", settings.model_path, settings.model_version, settings.threshold),
        ("segmenter", settings.segmentation_model_path, settings.segmentation_model_version, settings.segmentation_threshold),
    ):
        if version is not None:
            register_version(engine, settings, registry, kind, path, threshold, baseline_id=version)


def export_one(engine, registry, experiment_id):
    with engine.begin() as conn:
        event = conn.execute(select(audit_events).where(audit_events.c.mlflow_run_id.is_(None))
                             .order_by(audit_events.c.occurred_at, audit_events.c.id).limit(1)
                             .with_for_update(skip_locked=True)).mappings().one_or_none()
        if event is None:
            return False
        if event["action"] == "model_activated":
            kind = event["subject"]
            active_version = conn.scalar(select(model_slots.c.active_version).where(model_slots.c.kind == kind)
                                         .with_for_update())
            version = conn.scalar(select(model_versions.c.registry_version).where(model_versions.c.id == active_version))
            registry.alias(kind, version)
        run_id = registry.audit(experiment_id, event)
        conn.execute(update(audit_events).where(audit_events.c.id == event["id"]).values(mlflow_run_id=run_id))
    return True


def sync_registry(engine, settings, shutdown):
    if not settings.mlflow_url:
        return
    bootstrapped = False
    experiment_id = None
    with httpx.Client(base_url=settings.mlflow_url, timeout=5) as client:
        registry = Registry(client)
        while not shutdown.is_set():
            if not bootstrapped:
                try:
                    settings.model_store.mkdir(parents=True, exist_ok=True)
                    bootstrap(engine, settings, registry)
                    bootstrapped = True
                except Exception as error:
                    logger.warning("registry_bootstrap_failed error=%s", type(error).__name__)
            try:
                if experiment_id is None:
                    experiment_id = registry.experiment()
                while not shutdown.is_set() and export_one(engine, registry, experiment_id):
                    pass
            except Exception as error:
                logger.warning("registry_sync_failed error=%s", type(error).__name__)
            shutdown.wait(2)


def main():
    parser = ArgumentParser(description="Register a trusted standalone ONNX model from stdin")
    parser.add_argument("kind", choices=KINDS)
    parser.add_argument("--threshold", type=float, required=True)
    args = parser.parse_args()
    settings = Settings.from_env()
    if not settings.mlflow_url:
        parser.error("MLFLOW_TRACKING_URI is required")
    settings.model_store.mkdir(parents=True, exist_ok=True)
    engine = connect(settings.database_url)
    try:
        with NamedTemporaryFile(suffix=".onnx") as source, httpx.Client(base_url=settings.mlflow_url, timeout=10) as client:
            source.write(sys.stdin.buffer.read(MAX_MODEL_BYTES + 1))
            source.flush()
            print(register_version(engine, settings, Registry(client), args.kind, Path(source.name), args.threshold))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
