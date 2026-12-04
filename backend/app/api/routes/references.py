from __future__ import annotations

import json
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import CuratedReference
from app.db.session import get_db

router = APIRouter(prefix="/references", tags=["references"])

async def _get_references(
    db: AsyncSession,
    category_slug: str | None = None,
    style_tag: str | None = None,
    q: str | None = None,
    limit: int = 60,
    page: int = 1,
):
    # Base filter query (status approved)
    query = select(CuratedReference).where(CuratedReference.status == "approved")
    if category_slug:
        query = query.where(CuratedReference.category_slug == category_slug)
    if style_tag:
        query = query.where(CuratedReference.style_tags.like(f"%{style_tag}%"))
    if q:
        query = query.where(
            or_(
                CuratedReference.caption_text.ilike(f"%{q}%"),
                CuratedReference.category_slug.ilike(f"%{q}%"),
                CuratedReference.style_tags.ilike(f"%{q}%"),
            )
        )
    
    # Count query
    count_query = select(func.count(CuratedReference.id)).where(CuratedReference.status == "approved")
    if category_slug:
        count_query = count_query.where(CuratedReference.category_slug == category_slug)
    if style_tag:
        count_query = count_query.where(CuratedReference.style_tags.like(f"%{style_tag}%"))
    if q:
        count_query = count_query.where(
            or_(
                CuratedReference.caption_text.ilike(f"%{q}%"),
                CuratedReference.category_slug.ilike(f"%{q}%"),
                CuratedReference.style_tags.ilike(f"%{q}%"),
            )
        )
    
    total = await db.scalar(count_query) or 0

    # Pagination & items
    limit = max(1, min(100, limit))
    query = query.offset((page - 1) * limit).limit(limit).order_by(CuratedReference.created_at.desc())
    result = await db.execute(query)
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
                style_tags=json.loads(item.style_tags) if item.style_tags else [],
                color_palette=json.loads(item.color_palette) if item.color_palette else [],
                resolution=item.resolution,
                caption_text=item.caption_text,
                status=item.status,
                used_for_training=item.used_for_training,
            )
        )

    # Categories with true counts
    cat_query = (
        select(CuratedReference.category_slug, func.count(CuratedReference.id))
        .where(CuratedReference.status == "approved")
        .group_by(CuratedReference.category_slug)
    )
    cat_result = await db.execute(cat_query)
    categories = [
        {
            "slug": slug,
            "label": slug.replace("-", " ").title(),
            "count": count,
        }
        for slug, count in cat_result.all()
    ]

    return dict(items=reference_items, total=total, page=page, limit=limit, categories=categories)

@router.get("", response_model=dict)
async def list_references(
    category_slug: str | None = None,
    style_tag: str | None = None,
    q: str | None = None,
    limit: int = 60,
    page: int = 1,
    db: AsyncSession = Depends(get_db),
):
    return await _get_references(db, category_slug, style_tag, q, limit, page)
