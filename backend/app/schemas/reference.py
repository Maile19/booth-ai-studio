"""Skema referensi.

`category_slug` SENGAJA `str` (bukan Literal kategori statis). Taxonomy referensi
berjumlah lebih dari empat gaya dan terus bertambah dari `reference_categories`;
mengikat response ke empat slug lama menyebabkan 500 saat GET admin. Validasi
kenormalisasi JSON tetap dilakukan saat PATCH dan saat serialisasi.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ReferenceStatus = Literal["pending", "approved", "rejected"]


def _parse_json_list(value):
    """Kolom disimpan sebagai string JSON; normalisasi ke list[str]."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value if v not in (None, "")]
    if isinstance(value, str):
        if not value.strip():
            return []
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return [value]
        if isinstance(parsed, list):
            return [str(v) for v in parsed if v not in (None, "")]
        if parsed:
            return [str(parsed)]
    return []


def _parse_category_slugs(value):
    """Terima list[str] atau JSON-encoded string (serta slug tunggal).

    Frontend 3C-2 mengirim `category_slugs` sebagai JSON string karena kolom DB
    bertipe Text; klien modern juga boleh mengirim array langsung.
    """
    if value is None:
        return None
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return [text]
        if isinstance(parsed, list):
            return [str(v).strip() for v in parsed if str(v).strip()]
        if parsed:
            return [str(parsed)]
        return []
    if isinstance(value, (tuple, set)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [str(value)]


class ReferenceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_url: str | None = None
    image_url: str
    thumbnail_url: str | None = None
    category_slug: str = Field(min_length=1)
    style_tags: list[str] = Field(default_factory=list)
    color_palette: list[str] = Field(default_factory=list)
    resolution: str | None = None
    caption_text: str | None = None
    status: ReferenceStatus = "approved"
    used_for_training: bool = False


class ReferenceUpdate(BaseModel):
    """Patch admin: semua field opsional, `category_slugs` fleksibel tipe."""

    model_config = ConfigDict(extra="ignore")

    caption_text: str | None = None
    status: ReferenceStatus | None = None
    category_slug: str | None = Field(default=None, min_length=1)
    category_slugs: list[str] | str | None = None
    lighting_profile: str | None = None
    prompt_blueprint: str | None = None

    @field_validator("category_slugs", mode="before")
    @classmethod
    def _normalize_category_slugs(cls, value):
        return _parse_category_slugs(value)


class Reference(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    @field_validator("style_tags", "color_palette", mode="before")
    @classmethod
    def _parse_json_columns(cls, value):
        return _parse_json_list(value)

    @field_validator("category_slugs", mode="before")
    @classmethod
    def _normalize_category_slugs(cls, value):
        return _parse_json_list(value)

    id: str
    source_url: str | None = None
    image_url: str
    thumbnail_url: str | None = None
    category_slug: str
    style_tags: list[str] = Field(default_factory=list)
    color_palette: list[str] = Field(default_factory=list)
    resolution: str | None = None
    caption_text: str | None = None
    status: ReferenceStatus
    used_for_training: bool = False
    source_domain: str | None = None
    primary_style_slug: str | None = None
    category_slugs: list[str] = Field(default_factory=list)
    prompt_blueprint: str | None = None
    lighting_profile: str | None = None
    quality_score: float | None = None
    phash: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class HarvestAllStylesRequest(BaseModel):
    max_per_style: int = Field(default=4, ge=1, le=50)
    auto_approve: bool = True


class HarvestKeywordsRequest(BaseModel):
    keywords: list[str] = Field(min_length=1, max_length=100)
    max_per_keyword: int = Field(default=8, ge=1, le=50)
    style_hint: str | None = Field(default=None, max_length=80)
    auto_approve: bool = True


class IngestUrlsRequest(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=100)
    auto_approve: bool = True