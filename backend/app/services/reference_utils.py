"""Serialisasi kanonik referensi antara ORM dan response API.

Satu titik konversi agar `GET /api/admin/references`, `PATCH`,
`GET /api/references` dan `GET /api/references/{id}` selalu mengembalikan bentuk
konsisten: `category_slugs` selalu list[str], `thumbnail_url` punya fallback, dan
field lama/tidak ditemukan tidak boleh menggagalkan serialisasi.
"""
from __future__ import annotations

import json
from typing import Any

from app.db.models import CuratedReference


def _parse_json_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value if v not in (None, "")]
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return [value]
        if isinstance(parsed, list):
            return [str(v) for v in parsed if v not in (None, "")]
        if parsed:
            return [str(parsed)]
    return []


def enrich_reference(ref: CuratedReference) -> dict[str, Any]:
    """Ubah baris `CuratedReference` menjadi dict yang cocok dengan `Reference`."""
    slugs = _parse_json_list(ref.category_slugs)
    if not slugs and ref.category_slug:
        slugs = [ref.category_slug]

    try:
        style_tags = json.loads(ref.style_tags) if ref.style_tags else []
    except (TypeError, json.JSONDecodeError):
        style_tags = []
    if not isinstance(style_tags, list):
        style_tags = [style_tags] if style_tags else []

    try:
        color_palette = json.loads(ref.color_palette) if ref.color_palette else []
    except (TypeError, json.JSONDecodeError):
        color_palette = []
    if not isinstance(color_palette, list):
        color_palette = [color_palette] if color_palette else []

    return {
        "id": ref.id,
        "source_url": ref.source_url,
        "image_url": ref.image_url,
        "thumbnail_url": ref.thumbnail_url or ref.image_url,
        "category_slug": ref.category_slug,
        "category_slugs": slugs,
        "style_tags": style_tags,
        "color_palette": color_palette,
        "resolution": ref.resolution,
        "caption_text": ref.caption_text,
        "status": ref.status,
        "used_for_training": bool(ref.used_for_training),
        "source_domain": ref.source_domain,
        "primary_style_slug": ref.primary_style_slug,
        "prompt_blueprint": ref.prompt_blueprint,
        "lighting_profile": ref.lighting_profile,
        "quality_score": ref.quality_score,
        "phash": ref.phash,
        "created_at": ref.created_at,
        "updated_at": ref.updated_at,
    }