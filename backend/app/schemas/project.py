"""Kontrak input/output project — validasi ketat, batas dimensi eksplisit."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

BoothType = Literal["inline", "corner", "peninsula", "island"]
PRESETS: dict[str, tuple[int, int, int]] = {
    "3x3": (300, 300, 250),
    "3x6": (300, 600, 250),
    "6x6": (600, 600, 300),
}


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=120)
    booth_width_cm: int = Field(default=300, ge=50, le=3000, description="Panjang dinding depan (cm)")
    booth_length_cm: int = Field(default=300, ge=50, le=3000, description="Kedalaman booth (cm)")
    booth_height_cm: int = Field(default=250, ge=100, le=800, description="Tinggi dinding (cm)")
    booth_type: BoothType = "inline"
    reference_id: str | None = Field(default=None, max_length=36)
    lighting_preset: str = Field(default="expo_bright", max_length=50)
    light_intensity: float = Field(default=1.0, ge=0.0, le=2.0)
    light_warmth: float = Field(default=0.5, ge=0.0, le=1.0)
    light_ambience: float = Field(default=0.5, ge=0.0, le=1.0)
    preset: Literal["3x3", "3x6", "6x6", "custom"] | None = Field(
        default=None, description="Bila diisi selain 'custom', dimensi mengikuti preset"
    )

    @model_validator(mode="after")
    def _apply_preset(self) -> ProjectCreate:
        if self.preset and self.preset != "custom":
            w, l, h = PRESETS[self.preset]
            self.booth_width_cm, self.booth_length_cm, self.booth_height_cm = w, l, h
        return self


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    booth_width_cm: int
    booth_length_cm: int
    booth_height_cm: int
    booth_type: BoothType
    reference_id: str | None
    base_canvas_url: str | None = None
    lighting_preset: str
    light_intensity: float
    light_warmth: float
    light_ambience: float
    estimated_budget: int
    created_at: datetime
    updated_at: datetime


class ProjectUpdate(BaseModel):
    """Update parsial proyek. Semua field opsional; hanya field yang dikirim yang diubah."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1, max_length=120)
    booth_width_cm: int | None = Field(default=None, ge=50, le=3000)
    booth_length_cm: int | None = Field(default=None, ge=50, le=3000)
    booth_height_cm: int | None = Field(default=None, ge=100, le=800)
    booth_type: BoothType | None = None
    reference_id: str | None = Field(default=None, max_length=36)
    lighting_preset: str | None = Field(default=None, max_length=50)
    light_intensity: float | None = Field(default=None, ge=0.0, le=2.0)
    light_warmth: float | None = Field(default=None, ge=0.0, le=1.0)
    light_ambience: float | None = Field(default=None, ge=0.0, le=1.0)


PreprocessMode = Literal["empty", "front", "both"]


class ApplyReferencePayload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reference_id: str = Field(min_length=1, max_length=36)
    mode: PreprocessMode = Field(
        default="both",
        description="empty: bersihkan isi (sudut asli); front: tampak depan "
        "langsung; both: sekuensial keduanya (default, perilaku lama)",
    )


class ProjectDetail(ProjectRead):
    asset_count: int = 0
    placement_count: int = 0
    reference_image_url: str | None = None
    # Status generate base kanvas Meta AI: generated | skipped_no_key | failed.
    # None = endpoint lama/tanpa generate (kompatibel mundur).
    meta_ai_status: str | None = None
    # Peringatan ringkas Bahasa Indonesia untuk toast frontend (None bila OK).
    meta_ai_warning: str | None = None


class ViewRenderPayload(BaseModel):
    """Payload POST /projects/{id}/views/{view}/render."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    prompt: str | None = Field(
        default=None,
        max_length=2000,
        description="Catatan kustom user untuk AI pada view ini (opsional)",
    )


class ViewRenderResult(BaseModel):
    """Hasil render per-view (selalu HTTP 200; gagal = ok False, tanpa tulis)."""

    ok: bool
    view: str
    error: str | None = None
    views: dict | None = None
    base_canvas_url: str | None = None
