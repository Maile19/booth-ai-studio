from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, ConfigDict

ReferenceStatus = Literal["pending", "approved", "rejected"]

ReferenceCategory = Literal["tech-minimalist", "fnb-industrial", "luxury-cosmetic", "automotive"]

class ReferenceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_url: str
    image_url: str
    thumbnail_url: str
    category_slug: ReferenceCategory
    style_tags: list[str]
    color_palette: list[str]
    resolution: str
    caption_text: str
    status: ReferenceStatus
    used_for_training: bool = False

class Reference(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    source_url: str
    image_url: str
    thumbnail_url: str
    category_slug: ReferenceCategory
    style_tags: list[str]
    color_palette: list[str]
    resolution: str
    caption_text: str
    status: ReferenceStatus
    used_for_training: bool
