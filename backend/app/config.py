import math
import os
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import URL


@dataclass(frozen=True)
class LineConfig:
    name: str
    url: str
    command_token: str
    callback_token: str


def positive_float(name: str, default: str) -> float:
    value = float(os.getenv(name, default))
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return value


def model_digest(name: str, value: str) -> str:
    value = value.lower()
    if len(value) != 64 or any(digit not in "0123456789abcdef" for digit in value):
        raise ValueError(f"{name} must be a SHA-256 digest")
    return value


def database_url() -> str | URL:
    override = os.getenv("DATABASE_URL")
    if override:
        return override
    return URL.create(
        "postgresql+psycopg", username="steelvision", password=os.environ["POSTGRES_PASSWORD"],
        host=os.getenv("POSTGRES_HOST", "db"), database="steelvision",
    )


@dataclass(frozen=True)
class Settings:
    database_url: str | URL
    originals: Path
    model_path: Path
    model_sha256: str
    probe_token: str
    lines: dict[str, LineConfig]
    public_origin: str = "http://localhost:8000"
    cookie_secure: bool = False
    session_hours: int = 12
    default_duration: int = 60
    max_duration: int = 3600
    activation_window: float = 8
    delivery_grace: float = 6
    command_timeout: float = 3
    max_pixels: int = 12_000_000
    threshold: float = 0.5
    lease_seconds: float = 30
    max_attempts: int = 3
    masks: Path = Path("/data/masks")
    segmentation_model_path: Path = Path("/models/segmenter.onnx")
    segmentation_model_sha256: str | None = None
    segmentation_threshold: float = 0.5
    model_store: Path = Path("/data/model-versions")
    mlflow_url: str | None = None

    @property
    def model_version(self) -> str:
        return f"baseline_cnn_classifier:{self.model_sha256}"

    @property
    def segmentation_model_version(self) -> str | None:
        if self.segmentation_model_sha256 is not None:
            return f"baseline_unet_segmentator:{self.segmentation_model_sha256}"
        return None

    @classmethod
    def from_env(cls) -> "Settings":
        lines = {
            f"line-{number}": LineConfig(
                name=f"Line {number}",
                url=os.getenv(f"LINE_{number}_URL", f"http://line-{number}:8000"),
                command_token=os.environ[f"LINE_{number}_COMMAND_TOKEN"],
                callback_token=os.environ[f"LINE_{number}_CALLBACK_TOKEN"],
            )
            for number in (1, 2)
        }
        probe_token = os.environ["API_PROBE_TOKEN"]
        tokens = {probe_token}
        for line in lines.values():
            tokens.update([line.command_token, line.callback_token])
        if len(tokens) != 5 or "" in tokens:
            raise ValueError("Use five distinct non-empty service tokens")

        segmentation_sha256 = os.getenv("SEGMENTATION_MODEL_SHA256")
        settings = cls(
            database_url=database_url(),
            originals=Path(os.getenv("ORIGINALS_DIR", "/data/originals")),
            model_path=Path(os.getenv("MODEL_PATH", "/models/model.onnx")),
            model_sha256=model_digest("MODEL_SHA256", os.environ["MODEL_SHA256"]),
            probe_token=probe_token,
            lines=lines,
            public_origin=os.getenv("PUBLIC_ORIGIN", "http://localhost:8000").rstrip("/"),
            cookie_secure=os.getenv("COOKIE_SECURE", "0") == "1",
            default_duration=int(os.getenv("DEFAULT_RUN_SECONDS", "60")),
            max_duration=int(os.getenv("MAX_RUN_SECONDS", "3600")),
            activation_window=positive_float("ACTIVATION_WINDOW_SECONDS", "8"),
            delivery_grace=positive_float("LINE_DELIVERY_GRACE_SECONDS", "6"),
            command_timeout=positive_float("COMMAND_TIMEOUT_SECONDS", "3"),
            lease_seconds=positive_float("JOB_LEASE_SECONDS", "30"),
            max_pixels=int(os.getenv("MAX_IMAGE_PIXELS", "12000000")),
            masks=Path(os.getenv("MASKS_DIR", "/data/masks")),
            segmentation_model_path=Path(os.getenv("SEGMENTATION_MODEL_PATH", "/models/segmenter.onnx")),
            segmentation_model_sha256=(
                model_digest("SEGMENTATION_MODEL_SHA256", segmentation_sha256)
                if segmentation_sha256 is not None else None
            ),
            segmentation_threshold=positive_float("SEGMENTATION_THRESHOLD", "0.5"),
            model_store=Path(os.getenv("MODEL_STORE", "/data/model-versions")),
            mlflow_url=os.getenv("MLFLOW_TRACKING_URI") or None,
        )
        if not 1 <= settings.default_duration <= settings.max_duration <= 86400:
            raise ValueError("Run durations must be ordered and between 1 and 86400 seconds")
        if settings.max_pixels <= 0:
            raise ValueError("MAX_IMAGE_PIXELS must be positive")
        if settings.segmentation_threshold >= 1:
            raise ValueError("SEGMENTATION_THRESHOLD must be less than 1")
        return settings
