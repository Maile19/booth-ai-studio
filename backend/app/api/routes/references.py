from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CuratedReference
from app.db.session import get_db
from app.schemas.reference import Reference
from app.services.reference_utils import enrich_reference

router = APIRouter(prefix="/references", tags=["references"])


def _parse_json_list(value: str | None) -> list[Any]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except ValueError:
        return []
    return parsed if isinstance(parsed, list) else []


def _slug_match(slug_column, json_column, value: str):
    """Cocokkan slug di kolom utama atau di JSON category_slugs.

    LIKE pada JSON aman untuk slug taxonomy (karakter aman, tanpa wildcard).
    Baris lama yang belum punya category_slugs tetap cocok lewat kolom utama.
    """
    return or_(
        slug_column == value,
        json_column.like(f'%"{value}"%'),
    )


# Stopword generik booth untuk pencarian bertingkat: token ini cocok di
# mana-mana sehingga diabaikan pada Tier 1/2 (tetap dipakai di Tier 0).
_SEARCH_STOPWORDS = frozenset({"booth", "booths", "exhibition", "trade", "show", "display", "stand", "stands"})

# Kolom teks yang dicari oleh filter `q` (urutan stabil, superset kompatibel).
_SEARCH_COLUMNS = (
    CuratedReference.caption_text,
    CuratedReference.category_slug,
    CuratedReference.style_tags,
    CuratedReference.prompt_blueprint,
    CuratedReference.category_slugs,
    CuratedReference.source_url,
)


def _significant_tokens(query: str) -> list[str]:
    """Token bermakna dari query: lowercase, tanpa tanda baca tepi & stopword."""
    tokens: list[str] = []
    for raw in query.lower().split():
        cleaned = raw.strip(".,;:\"'()[]")
        if len(cleaned) > 1 and cleaned not in _SEARCH_STOPWORDS and cleaned not in tokens:
            tokens.append(cleaned)
    return tokens


def _token_clause(token: str):
    """Token cocok di kolom teks mana pun (OR)."""
    return or_(*[column.ilike(f"%{token}%") for column in _SEARCH_COLUMNS])


def _build_search_filter(q: str | None):
    """Kembalikan (filter, rank_case) pencarian bertingkat untuk `q`.

    Tier 0: frasa utuh (perilaku lama persis) -> rank 0.
    Tier 1: SEMUA token bermakna hadir (AND) -> rank 1.
    Tier 2: SALAH SATU token bermakna hadir (OR) -> rank 2.
    Query satu token (atau tanpa token bermakna) identik byte-dengan-byte
    dengan perilaku lama: himpunan hasil sama persis.
    """
    from sqlalchemy import and_, case

    if not q:
        return None, None
    tier0 = or_(*[column.ilike(f"%{q}%") for column in _SEARCH_COLUMNS])
    significant = _significant_tokens(q)
    if not significant:
        return tier0, None
    tier1 = and_(*[_token_clause(token) for token in significant])
    tier2 = or_(*[_token_clause(token) for token in significant])
    rank = case((tier0, 0), (tier1, 1), else_=2)
    return or_(tier0, tier1, tier2), rank


def _build_filters(
    *,
    category_slug: str | None,
    style: str | None,
    layout: str | None,
    structure: str | None,
    industry: str | None,
    size: str | None,
    lighting_profile: str | None,
    q: str | None,
) -> list:
    """Kumpulan filter yang dipakai bersama untuk COUNT dan SELECT."""
    filters: list[Any] = [CuratedReference.status == "approved"]

    if category_slug:
        filters.append(_slug_match(CuratedReference.category_slug, CuratedReference.category_slugs, category_slug))

    for value in (style, layout, structure, industry, size):
        if value:
            dim_filter = _slug_match(
                CuratedReference.category_slug, CuratedReference.category_slugs, value
            )
            if value == style:
                # Backward compatibility: style lama juga ditelusuri di style_tags.
                dim_filter = or_(
                    dim_filter,
                    CuratedReference.style_tags.like(f'%"{style}"%'),
                )
            filters.append(dim_filter)

    if lighting_profile:
        filters.append(CuratedReference.lighting_profile == lighting_profile)

    if q:
        search_filter, _ = _build_search_filter(q)
        if search_filter is not None:
            filters.append(search_filter)

    return filters


def _search_rank(q: str | None):
    """Ekspresi ranking pencarian bertingkat (None bila tanpa/Tier-0 saja)."""
    _, rank = _build_search_filter(q)
    return rank


async def _get_references(
    db: AsyncSession,
    category_slug: str | None = None,
    style: str | None = None,
    layout: str | None = None,
    structure: str | None = None,
    industry: str | None = None,
    size: str | None = None,
    lighting_profile: str | None = None,
    q: str | None = None,
    limit: int = 60,
    page: int = 1,
):
    filters = _build_filters(
        category_slug=category_slug,
        style=style,
        layout=layout,
        structure=structure,
        industry=industry,
        size=size,
        lighting_profile=lighting_profile,
        q=q,
    )

    total = await db.scalar(select(func.count(CuratedReference.id)).where(*filters)) or 0

    limit = max(1, min(100, limit))
    page = max(1, page)
    rank = _search_rank(q)
    ordering = (
        (rank.asc(), CuratedReference.created_at.desc(), CuratedReference.id.desc())
        if rank is not None
        else (CuratedReference.created_at.desc(), CuratedReference.id.desc())
    )
    result = await db.execute(
        select(CuratedReference)
        .where(*filters)
        .offset((page - 1) * limit)
        .limit(limit)
        .order_by(*ordering)
    )
    items = result.scalars().all()

    reference_items = []
    for item in items:
        reference_items.append(
            dict(
                id=item.id,
                source_url=item.source_url,
                image_url=item.image_url,
                thumbnail_url=item.thumbnail_url or item.image_url,
                category_slug=item.category_slug,
                style_tags=_parse_json_list(item.style_tags),
                color_palette=_parse_json_list(item.color_palette),
                resolution=item.resolution,
                caption_text=item.caption_text,
                status=item.status,
                used_for_training=item.used_for_training,
                # Metadata baru (tidak menghapus field lama).
                category_slugs=_parse_json_list(item.category_slugs),
                primary_style_slug=item.primary_style_slug,
                lighting_profile=item.lighting_profile,
                prompt_blueprint=item.prompt_blueprint,
                quality_score=item.quality_score,
                phash=item.phash,
                source_domain=item.source_domain,
                updated_at=item.updated_at,
            )
        )

    # Counts per category_slug utama (kompatibel dengan lama).
    cat_query = (
        select(CuratedReference.category_slug, func.count(CuratedReference.id))
        .where(CuratedReference.status == "approved")
        .group_by(CuratedReference.category_slug)
    )
    cat_result = await db.execute(cat_query)
    categories = [
        {"slug": slug, "label": slug.replace("-", " ").title(), "count": count}
        for slug, count in cat_result.all()
    ]

    return dict(
        items=reference_items,
        total=total,
        page=page,
        limit=limit,
        categories=categories,
    )


@router.get("")
async def list_references(
    category_slug: str | None = None,
    style: str | None = None,
    layout: str | None = None,
    structure: str | None = None,
    industry: str | None = None,
    size: str | None = None,
    lighting_profile: str | None = None,
    q: str | None = None,
    limit: int = 60,
    page: int = 1,
    db: AsyncSession = Depends(get_db),
):
    return await _get_references(
        db,
        category_slug=category_slug,
        style=style,
        layout=layout,
        structure=structure,
        industry=industry,
        size=size,
        lighting_profile=lighting_profile,
        q=q,
        limit=limit,
        page=page,
    )


@router.get("/{ref_id}", response_model=Reference)
async def get_reference(ref_id: str, db: AsyncSession = Depends(get_db)):
    """Detail publik satu referensi (hanya status approved).

    Memastikan workspace bisa menghydrate satu item tanpa memuat katalog 100+.
    """
    item = await db.scalar(
        select(CuratedReference).where(
            CuratedReference.id == ref_id,
            CuratedReference.status == "approved",
        )
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Not found")
    return Reference.model_validate(enrich_reference(item))