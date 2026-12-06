"""add_curated_reference_taxonomy_fields

Revision ID: d8e2a4c6f7b1
Revises: b673d281d5af
Create Date: 2026-12-06 00:00:00.000000

Menambahkan kolom metadata taxonomy/classifier ke `curated_references`.
Semua kolom baru nullable dan ditambah setelah data existing, sehingga 60 baris
live tidak terubah. `category_slugs` di-backfill dengan [category_slug] agar
filter multi-dimensi tetap kompatibel untuk baris lama.
"""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "d8e2a4c6f7b1"
down_revision: Union[str, None] = "b673d281d5af"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("curated_references", sa.Column("phash", sa.String(length=255), nullable=True))
    op.add_column("curated_references", sa.Column("source_domain", sa.String(length=255), nullable=True))
    op.add_column("curated_references", sa.Column("primary_style_slug", sa.String(length=80), nullable=True))
    op.add_column("curated_references", sa.Column("category_slugs", sa.Text(), nullable=True))
    op.add_column("curated_references", sa.Column("prompt_blueprint", sa.Text(), nullable=True))
    op.add_column("curated_references", sa.Column("lighting_profile", sa.String(length=100), nullable=True))
    op.add_column("curated_references", sa.Column("quality_score", sa.Float(), nullable=True))

    # Backfill non-destruktif: rujukan lama tetap punya pemetaan dimensi sendiri.
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, category_slug FROM curated_references WHERE category_slugs IS NULL")
    ).all()
    for row in rows:
        bind.execute(
            sa.text("UPDATE curated_references SET category_slugs = :value WHERE id = :id"),
            {"value": json.dumps([row.category_slug]), "id": row.id},
        )

    op.create_index("ix_curated_references_phash", "curated_references", ["phash"])


def downgrade() -> None:
    op.drop_index("ix_curated_references_phash", table_name="curated_references")
    op.drop_column("curated_references", "quality_score")
    op.drop_column("curated_references", "lighting_profile")
    op.drop_column("curated_references", "prompt_blueprint")
    op.drop_column("curated_references", "category_slugs")
    op.drop_column("curated_references", "primary_style_slug")
    op.drop_column("curated_references", "source_domain")
    op.drop_column("curated_references", "phash")