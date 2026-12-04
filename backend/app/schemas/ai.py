"""Kontrak input/output untuk AI Prompt Enhancer dan AI Render Studio."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PromptEnhanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    project_id: str | None = Field(default=None, max_length=36)
    prompt_raw: str = Field(min_length=1, max_length=1000, description="Prompt mentah pengguna")
    lighting_preset: str | None = Field(default=None, max_length=50, description="Bila kosong, pakai preset aktif dari proyek")
    lora_id: str | None = Field(default=None, max_length=36)


class PromptEnhanceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt_enhanced: str
    negative_prompt: str
    mode: Literal["mock", "live"]
    provider: str = "mock"
    fallback_reason: str | None = None
    context_brief: str | None = None


class RenderJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    prompt_raw: str
    prompt_hermes_enhanced: str | None = None
    lora_id: str | None = None
    strictness_level: float
    composite_url: str | None = None
    mask_url: str | None = None
    depth_url: str | None = None
    status: str
    output_png_url: str | None = None
    error_message: str | None = None
    # Transparansi provider (Tahap 4): "replicate" | "external-http" | "mock" | ""
    provider: str = ""
    # Alasan fallback ke mock bila provider eksternal gagal (kosong = tanpa fallback)
    fallback_reason: str | None = None
    render_time_ms: int | None = None
    created_at: datetime
    mode: str = "mock"


class RenderAcceptedResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    status: str
    mode: str