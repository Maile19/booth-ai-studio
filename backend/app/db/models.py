"""ORM models — 1:1 dengan docs/03-DATABASE_SCHEMA.md (8 tabel).

Ditulis portable: SQLite (dev/MVP) sekarang, PostgreSQL nanti tanpa ubah model.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="user", server_default="user")
    credits: Mapped[int] = mapped_column(Integer, nullable=False, default=20, server_default="20")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    projects: Mapped[list[Project]] = relationship(back_populates="user", cascade="all, delete-orphan")
    assets: Mapped[list[UserAsset]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    booth_width_cm: Mapped[int] = mapped_column(Integer, nullable=False, default=300, server_default="300")
    booth_length_cm: Mapped[int] = mapped_column(Integer, nullable=False, default=300, server_default="300")
    booth_height_cm: Mapped[int] = mapped_column(Integer, nullable=False, default=250, server_default="250")
    booth_type: Mapped[str] = mapped_column(String(20), nullable=False, default="inline", server_default="inline")
    reference_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("curated_references.id"), nullable=True, index=True
    )
    lighting_preset: Mapped[str] = mapped_column(
        String(50), nullable=False, default="expo_bright", server_default="expo_bright"
    )
    light_intensity: Mapped[float] = mapped_column(Float, nullable=False, default=1.0, server_default="1.0")
    light_warmth: Mapped[float] = mapped_column(Float, nullable=False, default=0.5, server_default="0.5")
    light_ambience: Mapped[float] = mapped_column(Float, nullable=False, default=0.5, server_default="0.5")
    canvas_json_state: Mapped[str | None] = mapped_column(Text, nullable=True)
    estimated_budget: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    user: Mapped[User] = relationship(back_populates="projects")
    placements: Mapped[list[CanvasPlacement]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    render_jobs: Mapped[list[RenderJob]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )


class UserAsset(Base):
    __tablename__ = "user_assets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    original_url: Mapped[str] = mapped_column(Text, nullable=False)
    nobg_png_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    dim_length_cm: Mapped[float] = mapped_column(Float, nullable=False)
    dim_width_cm: Mapped[float] = mapped_column(Float, nullable=False)
    dim_height_cm: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_unit_price: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    user: Mapped[User] = relationship(back_populates="assets")
    placements: Mapped[list[CanvasPlacement]] = relationship(
        back_populates="asset", cascade="all, delete-orphan"
    )


class CanvasPlacement(Base):
    __tablename__ = "canvas_placements"
    __table_args__ = (
        Index("ix_canvas_placements_project_z", "project_id", "z_index"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    asset_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("user_assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pos_x_px: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    pos_y_px: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    width_px: Mapped[float] = mapped_column(Float, nullable=False)
    height_px: Mapped[float] = mapped_column(Float, nullable=False)
    scale_ratio: Mapped[float] = mapped_column(Float, nullable=False, default=1.0, server_default="1.0")
    rotation_deg: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    z_index: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    flip_x: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    is_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    project: Mapped[Project] = relationship(back_populates="placements")
    asset: Mapped[UserAsset] = relationship(back_populates="placements")


class CuratedReference(Base):
    __tablename__ = "curated_references"
    __table_args__ = (
        Index("ix_curated_references_category_status", "category_slug", "status"),
        Index("ix_curated_references_training", "used_for_training"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_url: Mapped[str] = mapped_column(Text, nullable=False)
    thumbnail_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    category_slug: Mapped[str] = mapped_column(String(80), nullable=False)
    style_tags: Mapped[str | None] = mapped_column(Text, nullable=True)       # JSON array string
    color_palette: Mapped[str | None] = mapped_column(Text, nullable=True)    # JSON array hex
    resolution: Mapped[str | None] = mapped_column(String(40), nullable=True)
    caption_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="approved", server_default="approved")
    used_for_training: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


class AiModelLora(Base):
    __tablename__ = "ai_models_lora"
    __table_args__ = (Index("ix_ai_models_lora_category_active", "category_slug", "is_active"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category_slug: Mapped[str] = mapped_column(String(80), nullable=False)
    base_model: Mapped[str] = mapped_column(String(80), nullable=False, default="flux-dev", server_default="flux-dev")
    trigger_word: Mapped[str] = mapped_column(String(120), nullable=False)
    weights_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    dataset_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    training_status: Mapped[str] = mapped_column(String(20), nullable=False, default="idle", server_default="idle")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    training_jobs: Mapped[list[LoraTrainingJob]] = relationship(back_populates="lora_model", cascade="all, delete-orphan")


class LoraTrainingJob(Base):
    __tablename__ = "lora_training_jobs"
    __table_args__ = (Index("ix_lora_training_jobs_status", "status"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    lora_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("ai_models_lora.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    trigger_word: Mapped[str] = mapped_column(String(120), nullable=False)
    dataset_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", server_default="queued")
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="", server_default="")
    fallback_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    artifact_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    lora_model: Mapped[AiModelLora | None] = relationship(back_populates="training_jobs")



class RenderJob(Base):
    __tablename__ = "render_jobs"
    __table_args__ = (Index("ix_render_jobs_project_status", "project_id", "status"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    prompt_raw: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_hermes_enhanced: Mapped[str | None] = mapped_column(Text, nullable=True)
    lora_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("ai_models_lora.id"), nullable=True, index=True
    )
    strictness_level: Mapped[float] = mapped_column(Float, nullable=False, default=0.85, server_default="0.85")
    composite_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    mask_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    depth_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", server_default="queued")
    output_png_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Transparansi provider: "replicate" | "external-http" | "mock" | "" (mock/default)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="", server_default="")
    # Alasan fallback ke mock saat provider eksternal gagal (kosong = tanpa fallback)
    fallback_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    render_time_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    project: Mapped[Project] = relationship(back_populates="render_jobs")


class RabPricingConfig(Base):
    __tablename__ = "rab_pricing_config"
    # Spec [03]: INTEGER PRIMARY KEY AUTOINCREMENT. SQLAlchemy hanya memancarkan kata
    # kunci AUTOINCREMENT bila opsi dialek ini diset (diabaikan oleh PostgreSQL).
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_key: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    unit: Mapped[str] = mapped_column(String(40), nullable=False)
    price_per_unit: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )
