from __future__ import annotations

import json

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.session import get_db
from app.db.models import ReferenceCategory, AssetCategory, CuratedReference

router = APIRouter(prefix="/taxonomy", tags=["taxonomy"])


def _parse_slug_list(value: str | None) -> list[str]:
    """Membaca JSON array pada kolom category_slugs tanpa melempar error."""
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item) for item in parsed if isinstance(item, str)]


def count_approved_slugs(
    rows: list[tuple[str | None, str | None]],
) -> dict[str, int]:
    """Hitung frekuensi tiap slug di antara referensi approved.

    Setiap baris dihitung satu kali per slug unik di `category_slugs`. Baris
    legasi tanpa JSON tetap terhitung lewat `category_slug` primernya.
    """
    counts: dict[str, int] = {}
    for primary_slug, raw_slugs in rows:
        slugs = _parse_slug_list(raw_slugs)
        if not slugs:
            slugs = [primary_slug] if primary_slug else []
        for slug in dict.fromkeys(slugs):
            counts[slug] = counts.get(slug, 0) + 1
    return counts


@router.get("/reference-categories")
async def get_ref_categories(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(ReferenceCategory).filter(ReferenceCategory.is_active == True).order_by(ReferenceCategory.sort_order))
    categories = result.scalars().all()

    # approved_count harus menghitung SELURUH slug dimensi di category_slugs,
    # bukan hanya category_slug primer. Ini membuat tab style, layout, structure,
    # industry, dan size semuanya live setelah referensi dipetakan multi-tag.
    # Baris legacy tanpa category_slugs tetap ikut lewat category_slug.
    count_rows = (
        await db.execute(
            select(CuratedReference.category_slug, CuratedReference.category_slugs).where(
                CuratedReference.status == "approved"
            )
        )
    ).all()
    counts = count_approved_slugs([(row[0], row[1]) for row in count_rows])

    grouped = {}
    for cat in categories:
        if cat.dimension not in grouped:
            grouped[cat.dimension] = []
        count = counts.get(cat.slug, 0)
        grouped[cat.dimension].append({
            "id": cat.id,
            "slug": cat.slug,
            "name": cat.name,
            "name_id": cat.name_id,
            "description": cat.description,
            "approved_count": count
        })
    return grouped

@router.get("/asset-categories")
async def get_asset_categories(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(AssetCategory).filter(AssetCategory.is_active == True).order_by(AssetCategory.sort_order))
    categories = result.scalars().all()
    return [
        {
            "id": cat.id,
            "slug": cat.slug,
            "name": cat.name,
            "name_id": cat.name_id,
            "placement_zone": cat.placement_zone,
            "default_width_cm": cat.default_width_cm,
            "default_depth_cm": cat.default_depth_cm,
            "default_height_cm": cat.default_height_cm,
            "keywords": cat.keywords.split(",") if cat.keywords else []
        }
        for cat in categories
    ]
