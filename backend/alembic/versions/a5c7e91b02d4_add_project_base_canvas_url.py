"""add_project_base_canvas_url

Menambah kolom non-destruktif:
  * `projects.base_canvas_url` (Text nullable) — URL storage PERSISTEN hasil
    generate Meta AI muse-image-1.0 (booth kosong menghadap depan) yang menjadi
    base kanvas 2D aktif. NULL berarti frontend memakai `reference_image_url`
    mentah dari `curated_references`.

Aman untuk SQLite (ADD COLUMN nullable) dan PostgreSQL. Downgrade memakai
batch mode agar kompatibel SQLite.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "a5c7e91b02d4"
down_revision: Union[str, None] = "f4c1a7d2e9b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("base_canvas_url", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.drop_column("base_canvas_url")
