"""add_reference_job_error_log_and_reference_updated_at

Menambah dua kolom non-destruktif:
  * `reference_harvest_jobs.error_log` (Text nullable) untuk traceback ringkas.
  * `curated_references.updated_at` (DateTime NOT NULL) dengan default konstan,
    lalu backfill seluruh baris lama ke `created_at`.

`updated_at` memakai default konstan ('1970-01-01') agar aman untuk ALTER TABLE
ADD COLUMN pada SQLite (default non-constant CURRENT_TIMESTAMP ditolak). Baris
lama langsung di-backfill ke created_at; ORM memakai `default=datetime.utcnow`
untuk insert baru dan `onupdate=func.now()` untuk update.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "f4c1a7d2e9b3"
down_revision: Union[str, None] = "d8e2a4c6f7b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SENTINEL = "1970-01-01 00:00:00"


def upgrade() -> None:
    op.add_column("reference_harvest_jobs", sa.Column("error_log", sa.Text(), nullable=True))

    op.add_column(
        "curated_references",
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text(f"'{SENTINEL}'"),
        ),
    )
    bind = op.get_bind()
    bind.execute(
        sa.text("UPDATE curated_references SET updated_at = created_at WHERE updated_at = :sentinel"),
        {"sentinel": SENTINEL},
    )


def downgrade() -> None:
    op.drop_column("curated_references", "updated_at")
    op.drop_column("reference_harvest_jobs", "error_log")