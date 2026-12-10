"""Add engineering review history, model slots and durable audit events."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "engineering_reviews",
        sa.Column("frame_id", sa.Uuid, sa.ForeignKey("frames.id"), primary_key=True),
        sa.Column("revision", sa.Integer, primary_key=True),
        sa.Column("decision", sa.String(24), nullable=False),
        sa.Column("comment", sa.Text),
        sa.Column("reviewer_id", sa.Uuid, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("decision IN ('confirmed_defect','no_defect','needs_recheck')", name="ck_review_decision"),
    )
    op.create_table(
        "model_versions",
        sa.Column("id", sa.String(100), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("threshold", sa.Float, nullable=False),
        sa.Column("registry_version", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("kind", "sha256", name="uq_model_digest"),
        sa.CheckConstraint("kind IN ('classifier','segmenter')", name="ck_model_kind"),
        sa.CheckConstraint("threshold > 0 AND threshold < 1", name="ck_model_threshold"),
    )
    op.create_table(
        "model_slots",
        sa.Column("kind", sa.String(16), primary_key=True),
        sa.Column("active_version", sa.String(100), sa.ForeignKey("model_versions.id")),
    )
    op.execute("INSERT INTO model_slots (kind) VALUES ('classifier'), ('segmenter')")
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("actor_id", sa.Uuid, sa.ForeignKey("users.id")),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("subject", sa.String(100), nullable=False),
        sa.Column("details", sa.JSON, nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("mlflow_run_id", sa.String(64)),
    )
    op.create_index("ix_audit_pending", "audit_events", ["occurred_at"],
                    postgresql_where=sa.text("mlflow_run_id IS NULL"))


def downgrade() -> None:
    op.drop_index("ix_audit_pending", table_name="audit_events")
    for name in ("audit_events", "model_slots", "model_versions", "engineering_reviews"):
        op.drop_table(name)
