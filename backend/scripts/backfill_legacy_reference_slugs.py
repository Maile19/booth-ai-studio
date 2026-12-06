"""
Backfill slug legasi -> kanonik pada CuratedReference.

Tujuan:
  60 baris legasi (automotive / fnb-industrial / luxury-cosmetic / tech-minimalist)
  dipetakan ke style + industry kanonik tanpa menghapus atau merusak baris apa pun.

Aturan idempotent:
  * category_slug  -> style kanonik primer
  * category_slugs -> array unik = slug kanonik lama (bukan legasi) + style + industry
  * baris yang sudah kanonik tidak ditulis ulang (updated_at tidak ikut berubah)

Jalankan dari folder backend:
  .venv/bin/python scripts/backfill_legacy_reference_slugs.py
  .venv/bin/python scripts/backfill_legacy_reference_slugs.py --dry-run
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select  # noqa: E402

from app.db.models import CuratedReference  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402

# Peta legasi -> (style kanonik primer, industry kanonik).
LEGACY_REFERENCE_MAP: dict[str, dict[str, str]] = {
    "automotive": {
        "primary_style_slug": "modern_geometric",
        "industry_slug": "automotive_heavy",
    },
    "fnb-industrial": {
        "primary_style_slug": "industrial_raw",
        "industry_slug": "fnb_culinary",
    },
    "luxury-cosmetic": {
        "primary_style_slug": "luxury_boutique",
        "industry_slug": "fashion_beauty",
    },
    "tech-minimalist": {
        "primary_style_slug": "minimalist_scandi",
        "industry_slug": "tech_startup",
    },
}

LEGACY_SLUGS = frozenset(LEGACY_REFERENCE_MAP)


def _parse_slugs(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item) for item in parsed if isinstance(item, str)]


def _desired_slugs(row: CuratedReference) -> list[str]:
    """Slug kanonik final: sisihkan slug legasi, lalu tambahkan pasangan baru."""
    existing = _parse_slugs(row.category_slugs)
    canonical_existing = [slug for slug in existing if slug not in LEGACY_SLUGS]
    mapping = LEGACY_REFERENCE_MAP.get(row.category_slug or "")
    if mapping is None:
        # Bukan baris legasi: jangan sentuh.
        return existing
    desired = canonical_existing + [
        mapping["primary_style_slug"],
        mapping["industry_slug"],
    ]
    # Hapus duplikat mempertahankan urutan; style selalu pertama.
    seen: set[str] = set()
    ordered: list[str] = []
    for slug in desired:
        if slug and slug not in seen:
            seen.add(slug)
            ordered.append(slug)
    if mapping["primary_style_slug"] not in ordered:
        ordered.insert(0, mapping["primary_style_slug"])
    return ordered


def _needs_update(row: CuratedReference) -> bool:
    if row.category_slug not in LEGACY_SLUGS:
        return False
    mapping = LEGACY_REFERENCE_MAP[row.category_slug]
    return row.category_slug != mapping["primary_style_slug"] or _parse_slugs(row.category_slugs) != _desired_slugs(row)


async def main(dry_run: bool = False) -> int:
    async with AsyncSessionLocal() as db:
        total_before = await db.scalar(select(func.count()).select_from(CuratedReference)) or 0
        rows = (await db.execute(select(CuratedReference).order_by(CuratedReference.created_at))).scalars().all()

        stats = {legacy: {"scanned": 0, "updated": 0, "skipped": 0} for legacy in LEGACY_SLUGS}
        updated_rows = 0
        canonical_rows = 0

        for row in rows:
            mapping = LEGACY_REFERENCE_MAP.get(row.category_slug or "")
            if mapping is None:
                # Sudah kanonik (bukan legasi): dihitung sebagai terlewati.
                canonical_rows += 1
                continue

            legacy = row.category_slug
            stats[legacy]["scanned"] += 1
            desired = _desired_slugs(row)
            if not _needs_update(row):
                stats[legacy]["skipped"] += 1
                continue

            updated_rows += 1
            stats[legacy]["updated"] += 1
            print(f"  ~ {legacy} -> {mapping['primary_style_slug']} | {desired}")
            if not dry_run:
                row.category_slug = mapping["primary_style_slug"]
                row.category_slugs = json.dumps(desired, ensure_ascii=False)

        if dry_run:
            await db.rollback()
        else:
            await db.commit()

        total_after = (
            await db.scalar(select(func.count()).select_from(CuratedReference))
            if not dry_run
            else total_before
        )

        print("\nRingkasan:")
        for legacy, values in stats.items():
            print(
                f"  {legacy:<18} scanned={values['scanned']} "
                f"updated={values['updated'] if not dry_run else '-'} "
                f"skipped={values['skipped']}"
            )
        print(f"  total rows: {total_before} -> {total_after}")
        print(f"  rows to update: {updated_rows} | already canonical: {canonical_rows}")
        if dry_run:
            print("  (dry-run: database tidak diubah)")

        # Validasi: tidak boleh ada sisa slug legasi pada baris terpetakan.
        if dry_run:
            print("  (dry-run: sisa slug legasi belum diperbarui, database tidak diubah)")
            return 0

        remaining = await db.scalar(
            select(func.count()).select_from(CuratedReference).where(CuratedReference.category_slug.in_(list(LEGACY_SLUGS)))
        ) or 0
        print(f"  legacy slug remaining: {remaining}")
        return 0 if remaining == 0 else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Backfill legacy CuratedReference slugs to canonical taxonomy.")
    parser.add_argument("--dry-run", action="store_true", help="Tampilkan rencana tanpa menulis ke database.")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(dry_run=args.dry_run)))