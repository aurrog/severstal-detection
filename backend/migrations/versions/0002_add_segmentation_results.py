"""Add segmentation profiles, processing state, and mask metadata."""

import sqlalchemy as sa
from alembic import op


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("inspections", sa.Column("segmentation_model_version", sa.String(100)))
    op.add_column("inspections", sa.Column("segmentation_threshold", sa.Float))
    op.add_column("inspections", sa.Column("segmentation_attempts", sa.Integer, nullable=False, server_default="0"))
    op.add_column("inspections", sa.Column("segmentation_error_code", sa.String(40)))
    op.add_column("inspections", sa.Column("mask_artifact", sa.Uuid))
    op.add_column("inspections", sa.Column("masks", sa.JSON))
    op.add_column("inspections", sa.Column("classified_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    # Translate statuses that the preceding API schema cannot read.
    op.execute(
        "UPDATE inspections SET segmentation_status = 'unavailable' "
        "WHERE segmentation_status IN ('pending', 'completed', 'failed')"
    )
    for column in (
        "classified_at", "masks", "mask_artifact", "segmentation_error_code",
        "segmentation_attempts", "segmentation_threshold", "segmentation_model_version",
    ):
        op.drop_column("inspections", column)
