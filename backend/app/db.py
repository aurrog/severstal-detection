from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    create_engine,
    false,
)

ACTIVE_RUN = ("starting", "running", "stopping")

metadata = MetaData()
users = Table(
    "users", metadata,
    Column("id", Uuid, primary_key=True),
    Column("username", String(80), nullable=False, unique=True),
    Column("password_hash", Text, nullable=False),
    Column("role", String(16), nullable=False, server_default="operator"),
    Column("can_force_segmentation", Boolean, nullable=False, server_default=false()),
    Column("deleted_at", DateTime(timezone=True)),
    CheckConstraint("role IN ('operator','engineer','manager','admin')", name="ck_user_role"),
    CheckConstraint("NOT can_force_segmentation OR role = 'operator'", name="ck_user_force_operator"),
)
sessions = Table(
    "sessions", metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("user_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("revoked_at", DateTime(timezone=True)),
)
lines = Table(
    "lines", metadata,
    Column("id", String(32), primary_key=True),
    Column("name", String(80), nullable=False),
)
user_line_access = Table(
    "user_line_access", metadata,
    Column("user_id", Uuid, ForeignKey("users.id"), primary_key=True),
    Column("line_id", String(32), ForeignKey("lines.id"), primary_key=True),
)
runs = Table(
    "line_runs", metadata,
    Column("id", Uuid, primary_key=True),
    Column("line_id", String(32), ForeignKey("lines.id"), nullable=False),
    Column("initiator_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("request_key", String(128), nullable=False),
    Column("duration_seconds", Integer, nullable=False),
    Column("status", String(16), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("accept_until", DateTime(timezone=True), nullable=False),
    Column("finish_deadline", DateTime(timezone=True), nullable=False),
    Column("activation_dispatched_at", DateTime(timezone=True)),
    Column("activated_at", DateTime(timezone=True)),
    Column("stop_requested_at", DateTime(timezone=True)),
    Column("deactivate_retry_at", DateTime(timezone=True)),
    Column("deactivate_acked_at", DateTime(timezone=True)),
    Column("ended_at", DateTime(timezone=True)),
    Column("reason", String(40)),
    Column("end_event", JSON),
    UniqueConstraint("initiator_id", "request_key", name="uq_run_request"),
    CheckConstraint("duration_seconds > 0", name="ck_run_duration"),
    CheckConstraint(
        "status IN ('starting','running','stopping','completed','stopped','failed','timed_out')",
        name="ck_run_status",
    ),
)
Index("uq_line_active_run", runs.c.line_id, unique=True, postgresql_where=runs.c.status.in_(ACTIVE_RUN))
Index("ix_run_history", runs.c.line_id, runs.c.created_at)
frames = Table(
    "frames", metadata,
    Column("id", Uuid, primary_key=True),
    Column("source", String(8), nullable=False),
    Column("run_id", Uuid, ForeignKey("line_runs.id")),
    Column("sequence_no", BigInteger),
    Column("uploaded_by", Uuid, ForeignKey("users.id")),
    Column("request_key", String(128)),
    Column("received_at", DateTime(timezone=True), nullable=False),
    Column("sheet_id", String(80)),
    Column("batch_id", String(80)),
    Column("captured_at", DateTime(timezone=True)),
    Column("path", String(40), nullable=False, unique=True),
    Column("mime", String(12), nullable=False),
    Column("size_bytes", Integer, nullable=False),
    Column("width", Integer, nullable=False),
    Column("height", Integer, nullable=False),
    Column("sha256", String(64), nullable=False),
    UniqueConstraint("run_id", "sequence_no", name="uq_frame_sequence"),
    UniqueConstraint("uploaded_by", "request_key", name="uq_upload_request"),
    CheckConstraint(
        """(source = 'line' AND run_id IS NOT NULL AND sequence_no IS NOT NULL AND sequence_no > 0
            AND uploaded_by IS NULL AND request_key IS NULL)
        OR (source = 'manual' AND run_id IS NULL AND sequence_no IS NULL
            AND uploaded_by IS NOT NULL AND request_key IS NOT NULL)""",
        name="ck_frame_source",
    ),
)
Index("ix_upload_history", frames.c.uploaded_by, frames.c.received_at)
Index("ix_frames_received", frames.c.received_at, frames.c.id)
inspections = Table(
    "inspections", metadata,
    Column("id", Uuid, primary_key=True),
    Column("frame_id", Uuid, ForeignKey("frames.id"), nullable=False, unique=True),
    Column("status", String(16), nullable=False),
    Column("model_version", String(100), nullable=False),
    Column("threshold", Float, nullable=False),
    Column("probability", Float),
    Column("segmentation_status", String(24)),
    Column("segmentation_model_version", String(100)),
    Column("segmentation_threshold", Float),
    Column("segmentation_attempts", Integer, nullable=False, server_default="0"),
    Column("segmentation_error_code", String(40)),
    Column("forced_segmentation_requested_at", DateTime(timezone=True)),
    Column("mask_artifact", Uuid),
    Column("masks", JSON),
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("queued_at", DateTime(timezone=True), nullable=False),
    Column("available_at", DateTime(timezone=True), nullable=False),
    Column("started_at", DateTime(timezone=True)),
    Column("classified_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
    Column("lease_until", DateTime(timezone=True)),
    Column("lease_token", Uuid),
    Column("error_code", String(40)),
    CheckConstraint("status IN ('queued','processing','completed','failed')", name="ck_inspection_status"),
    CheckConstraint("probability BETWEEN 0 AND 1", name="ck_inspection_probability"),
    CheckConstraint("threshold BETWEEN 0 AND 1", name="ck_inspection_threshold"),
)
Index("ix_inspection_queue", inspections.c.status, inspections.c.available_at)
Index("ix_inspection_lease", inspections.c.status, inspections.c.lease_until)
segmentation_requests = Table(
    "segmentation_requests", metadata,
    Column("user_id", Uuid, ForeignKey("users.id"), primary_key=True),
    Column("request_key", String(128), primary_key=True),
    Column("inspection_id", Uuid, ForeignKey("inspections.id"), nullable=False),
    Column("requested_at", DateTime(timezone=True), nullable=False),
)
engineering_reviews = Table(
    "engineering_reviews", metadata,
    Column("frame_id", Uuid, ForeignKey("frames.id"), primary_key=True),
    Column("revision", Integer, primary_key=True),
    Column("decision", String(24), nullable=False),
    Column("comment", Text),
    Column("reviewer_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("decision IN ('confirmed_defect','no_defect','needs_recheck')", name="ck_review_decision"),
)
model_versions = Table(
    "model_versions", metadata,
    Column("id", String(100), primary_key=True),
    Column("kind", String(16), nullable=False),
    Column("sha256", String(64), nullable=False),
    Column("threshold", Float, nullable=False),
    Column("registry_version", String(32), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("kind", "sha256", name="uq_model_digest"),
    CheckConstraint("kind IN ('classifier','segmenter')", name="ck_model_kind"),
    CheckConstraint("threshold > 0 AND threshold < 1", name="ck_model_threshold"),
)
model_slots = Table(
    "model_slots", metadata,
    Column("kind", String(16), primary_key=True),
    Column("active_version", String(100), ForeignKey("model_versions.id")),
)
audit_events = Table(
    "audit_events", metadata,
    Column("id", Uuid, primary_key=True),
    Column("actor_id", Uuid, ForeignKey("users.id")),
    Column("action", String(40), nullable=False),
    Column("subject", String(100), nullable=False),
    Column("details", JSON, nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("mlflow_run_id", String(64)),
)
Index("ix_audit_pending", audit_events.c.occurred_at, postgresql_where=audit_events.c.mlflow_run_id.is_(None))


def connect(database_url: str):
    return create_engine(database_url, pool_pre_ping=True, connect_args={"connect_timeout": 4})
