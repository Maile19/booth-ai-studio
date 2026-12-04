"""add provider + fallback_reason to render_jobs

Revision ID: b7d4e2a91c30
Revises: c1e2a8c79de3
Create Date: 2026-12-05 03:40:00.000000

Kolom transparansi operasional: provider yang dipakai dan alasan fallback ke mock
agar kegagalan provider eksternal tidak sembunyi-sembunyi di produksi.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b7d4e2a91c30"
down_revision: Union[str, None] = "c1e2a8c79de3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("render_jobs", sa.Column("provider", sa.String(length=40), nullable=False, server_default=""))
    op.add_column("render_jobs", sa.Column("fallback_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("render_jobs", "fallback_reason")
    op.drop_column("render_jobs", "provider")