"""Add account permissions, frame metadata and manual segmentation requests."""

import sqlalchemy as sa
from alembic import op


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("role", sa.String(16), nullable=False, server_default="operator"))
    op.add_column("users", sa.Column("can_force_segmentation", sa.Boolean, nullable=False, server_default=sa.false()))
    op.create_check_constraint("ck_user_role", "users", "role IN ('operator','engineer','manager','admin')")
    op.create_check_constraint("ck_user_force_operator", "users", "NOT can_force_segmentation OR role = 'operator'")
    op.add_column("frames", sa.Column("sheet_id", sa.String(80)))
    op.add_column("frames", sa.Column("batch_id", sa.String(80)))
    op.add_column("frames", sa.Column("captured_at", sa.DateTime(timezone=True)))
    op.create_index("ix_frames_received", "frames", ["received_at", "id"])
    op.add_column("inspections", sa.Column("forced_segmentation_requested_at", sa.DateTime(timezone=True)))
    op.create_table(
        "segmentation_requests",
        sa.Column("user_id", sa.Uuid, sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("request_key", sa.String(128), primary_key=True),
        sa.Column("inspection_id", sa.Uuid, sa.ForeignKey("inspections.id"), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("segmentation_requests")
    op.drop_column("inspections", "forced_segmentation_requested_at")
    op.drop_index("ix_frames_received", table_name="frames")
    for name in ("captured_at", "batch_id", "sheet_id"):
        op.drop_column("frames", name)
    for name in ("ck_user_force_operator", "ck_user_role"):
        op.drop_constraint(name, "users", type_="check")
    op.drop_column("users", "can_force_segmentation")
    op.drop_column("users", "role")
