"""create mvp persistence

Revision ID: 0001
Revises: none
Create Date: 2026-11-30 19:41:42.292291

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0001'
down_revision: str | tuple[str, ...] | None = None
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'lines',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('name', sa.String(length=80), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'users',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('username', sa.String(length=80), nullable=False),
        sa.Column('password_hash', sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('username'),
    )
    op.create_table(
        'line_runs',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('line_id', sa.String(length=32), nullable=False),
        sa.Column('initiator_id', sa.Uuid(), nullable=False),
        sa.Column('request_key', sa.String(length=128), nullable=False),
        sa.Column('duration_seconds', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('accept_until', sa.DateTime(timezone=True), nullable=False),
        sa.Column('finish_deadline', sa.DateTime(timezone=True), nullable=False),
        sa.Column('activation_dispatched_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('activated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('stop_requested_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('deactivate_retry_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('deactivate_acked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('reason', sa.String(length=40), nullable=True),
        sa.Column('end_event', sa.JSON(), nullable=True),
        sa.CheckConstraint(
            "status IN ('starting','running','stopping','completed','stopped','failed','timed_out')",
            name='ck_run_status',
        ),
        sa.CheckConstraint('duration_seconds > 0', name='ck_run_duration'),
        sa.ForeignKeyConstraint(['initiator_id'], ['users.id']),
        sa.ForeignKeyConstraint(['line_id'], ['lines.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('initiator_id', 'request_key', name='uq_run_request'),
    )
    op.create_index('ix_run_history', 'line_runs', ['line_id', 'created_at'], unique=False)
    op.create_index('uq_line_active_run', 'line_runs', ['line_id'], unique=True, postgresql_where=sa.text("status IN ('starting', 'running', 'stopping')"))
    op.create_table(
        'sessions',
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('token_hash'),
    )
    op.create_table(
        'user_line_access',
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('line_id', sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(['line_id'], ['lines.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('user_id', 'line_id'),
    )
    op.create_table(
        'frames',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('source', sa.String(length=8), nullable=False),
        sa.Column('run_id', sa.Uuid(), nullable=True),
        sa.Column('sequence_no', sa.BigInteger(), nullable=True),
        sa.Column('uploaded_by', sa.Uuid(), nullable=True),
        sa.Column('request_key', sa.String(length=128), nullable=True),
        sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('path', sa.String(length=40), nullable=False),
        sa.Column('mime', sa.String(length=12), nullable=False),
        sa.Column('size_bytes', sa.Integer(), nullable=False),
        sa.Column('width', sa.Integer(), nullable=False),
        sa.Column('height', sa.Integer(), nullable=False),
        sa.Column('sha256', sa.String(length=64), nullable=False),
        sa.CheckConstraint(
            "(source = 'line' AND run_id IS NOT NULL AND sequence_no IS NOT NULL AND sequence_no > 0\n            AND uploaded_by IS NULL AND request_key IS NULL)\n        OR (source = 'manual' AND run_id IS NULL AND sequence_no IS NULL\n            AND uploaded_by IS NOT NULL AND request_key IS NOT NULL)",
            name='ck_frame_source',
        ),
        sa.ForeignKeyConstraint(['run_id'], ['line_runs.id']),
        sa.ForeignKeyConstraint(['uploaded_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('path'),
        sa.UniqueConstraint('run_id', 'sequence_no', name='uq_frame_sequence'),
        sa.UniqueConstraint('uploaded_by', 'request_key', name='uq_upload_request'),
    )
    op.create_index('ix_upload_history', 'frames', ['uploaded_by', 'received_at'], unique=False)
    op.create_table(
        'inspections',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('frame_id', sa.Uuid(), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('model_version', sa.String(length=100), nullable=False),
        sa.Column('threshold', sa.Float(), nullable=False),
        sa.Column('probability', sa.Float(), nullable=True),
        sa.Column('segmentation_status', sa.String(length=24), nullable=True),
        sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
        sa.Column('queued_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('available_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('lease_until', sa.DateTime(timezone=True), nullable=True),
        sa.Column('lease_token', sa.Uuid(), nullable=True),
        sa.Column('error_code', sa.String(length=40), nullable=True),
        sa.CheckConstraint("status IN ('queued','processing','completed','failed')", name='ck_inspection_status'),
        sa.CheckConstraint('probability BETWEEN 0 AND 1', name='ck_inspection_probability'),
        sa.CheckConstraint('threshold BETWEEN 0 AND 1', name='ck_inspection_threshold'),
        sa.ForeignKeyConstraint(['frame_id'], ['frames.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('frame_id'),
    )
    op.create_index('ix_inspection_lease', 'inspections', ['status', 'lease_until'], unique=False)
    op.create_index('ix_inspection_queue', 'inspections', ['status', 'available_at'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_inspection_queue', table_name='inspections')
    op.drop_index('ix_inspection_lease', table_name='inspections')
    op.drop_table('inspections')
    op.drop_index('ix_upload_history', table_name='frames')
    op.drop_table('frames')
    op.drop_table('user_line_access')
    op.drop_table('sessions')
    op.drop_index('uq_line_active_run', table_name='line_runs', postgresql_where=sa.text("status IN ('starting', 'running', 'stopping')"))
    op.drop_index('ix_run_history', table_name='line_runs')
    op.drop_table('line_runs')
    op.drop_table('users')
    op.drop_table('lines')
