"""add_reference_harvest_jobs

Revision ID: b673d281d5af
Revises: 7786b3adb6f2
Create Date: 2026-12-05 23:59:06.403993
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b673d281d5af'
down_revision: Union[str, None] = '7786b3adb6f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'reference_harvest_jobs',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('type', sa.String(20), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='queued'),
        sa.Column('processed_count', sa.Integer, nullable=False, server_default='0'),
        sa.Column('approved_count', sa.Integer, nullable=False, server_default='0'),
        sa.Column('pending_count', sa.Integer, nullable=False, server_default='0'),
        sa.Column('rejected_count', sa.Integer, nullable=False, server_default='0'),
        sa.Column('duplicate_count', sa.Integer, nullable=False, server_default='0'),
        sa.Column('failed_count', sa.Integer, nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_reference_harvest_jobs_status', 'reference_harvest_jobs', ['status'])


def downgrade() -> None:
    op.drop_table('reference_harvest_jobs')
