"""Kontrak penempatan aset di kanvas (canvas_placements) + state kanvas.

Semua koordinat dalam piksel virtual stage 1024x768 (lihat docs/04-CANVAS_SPEC.md).
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_STATE_CHARS = 500_000


class PlacementCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_id: str = Field(..., min_length=1, max_length=36)
    pos_x_px: float = Field(0.0, ge=-20000, le=20000)
    pos_y_px: float = Field(0.0, ge=-20000, le=20000)
    width_px: float = Field(..., gt=0, le=20000)
    height_px: float = Field(..., gt=0, le=20000)
    scale_ratio: float = Field(1.0, gt=0, le=50)
    rotation_deg: float = Field(0.0, ge=-360, le=360)
    z_index: int = Field(1, ge=0, le=9999)
    flip_x: bool = False
    is_locked: bool = False


class PlacementUpdate(BaseModel):
    """Update parsial: hanya field yang dikirim yang berubah."""

    model_config = ConfigDict(extra="forbid")

    pos_x_px: float | None = Field(None, ge=-20000, le=20000)
    pos_y_px: float | None = Field(None, ge=-20000, le=20000)
    width_px: float | None = Field(None, gt=0, le=20000)
    height_px: float | None = Field(None, gt=0, le=20000)
    scale_ratio: float | None = Field(None, gt=0, le=50)
    rotation_deg: float | None = Field(None, ge=-360, le=360)
    z_index: int | None = Field(None, ge=0, le=9999)
    flip_x: bool | None = None
    is_locked: bool | None = None


class PlacementRead(BaseModel):
    """Penempatan + metadata aset, supaya kanvas tidak perlu join manual di klien."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    asset_id: str
    pos_x_px: float
    pos_y_px: float
    width_px: float
    height_px: float
    scale_ratio: float
    rotation_deg: float
    z_index: int
    flip_x: bool
    is_locked: bool
    updated_at: datetime

    # metadata aset terkait
    asset_name: str | None = None
    asset_category: str | None = None
    asset_image_url: str | None = None
    asset_dim_length_cm: float | None = None
    asset_dim_width_cm: float | None = None
    asset_dim_height_cm: float | None = None


class CanvasStatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    canvas_json_state: str | None = Field(None, max_length=MAX_STATE_CHARS)
    lighting_preset: Literal[
        "expo_daylight",
        "warm_boutique",
        "dramatic_spotlight",
        "neon_futuristic",
        "expo_bright",
        "warm_gallery",
        "dramatic_spot",
        "cool_tech",
        "natural_day",
    ] = "expo_bright"
    light_intensity: float = Field(default=1.0, ge=0.0, le=2.0)
    light_warmth: float = Field(default=0.5, ge=0.0, le=1.0)
    light_ambience: float = Field(default=0.5, ge=0.0, le=1.0)


class CanvasStateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    canvas_json_state: str | None
    lighting_preset: str
    light_intensity: float
    light_warmth: float
    light_ambience: float
    updated_at: datetime
