"""Konfigurasi terpusat. Semua rahasia lewat environment / .env, tidak pernah hardcoded."""
from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from dotenv import dotenv_values
from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("booth.config")

# Kredensil layanan eksternal yang disimpan di backend/.env. File ini TIDAK boleh menimpa
# variabel infrastruktur (DATABASE_URL, STORAGE_*, ENVIRONMENT, S3_*) yang tetap kepemilikan
# deployment/systemd — hanya URL & key layanan eksternal yang dimuat, dan hanya bila
# variabelnya belum ada di environment proses.
_EXTRA_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"  # backend/.env
_EXTERNAL_SERVICE_ENV_KEYS = (
    "GPU_RENDER_API_URL",
    "GPU_RENDER_API_KEY",
    "LORA_TRAINING_API_URL",
    "LORA_TRAINING_API_KEY",
    "VISION_GATEWAY_URL",
    "VISION_GATEWAY_API_KEY",
    "VISION_GATEWAY_MODEL",
    "MODEL_API_KEY",
    "META_AI_BASE_URL",
    "META_AI_IMAGE_MODEL",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "PUBLIC_BASE_URL",
)


def _load_backend_service_env() -> None:
    """Muat kredensil layanan eksternal dari backend/.env (bila belum diset)."""
    if not _EXTRA_ENV_FILE.is_file():
        return
    try:
        values = dotenv_values(_EXTRA_ENV_FILE)
    except Exception:  # pragma: no cover - file tidak valid
        logger.warning("backend/.env tidak bisa dibaca, lewati pemuatan kredensil eksternal")
        return
    loaded = []
    for key in _EXTERNAL_SERVICE_ENV_KEYS:
        value = values.get(key)
        if value and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    if loaded:
        logger.info("Kredensil layanan eksternal dimuat dari backend/.env: %s", ", ".join(loaded))


_load_backend_service_env()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file="../.env", extra="ignore")

    app_name: str = "Booth AI Studio API"
    version: str = "0.1.0"
    environment: str = "development"
    debug: bool = True

    # CORS: origin frontend (Next.js di port 5050)
    cors_origins: list[str] = [
        "http://localhost:5050",
        "http://127.0.0.1:5050",
        "https://localhost:5050",
    ]

    # Database (Fase 1.1: SQLite WAL untuk dev/MVP, PostgreSQL untuk produksi)
    database_url: str = "sqlite+aiosqlite:///./booth_dev.db"
    sql_echo: bool = False

    # Object storage (Tahap 1: abstraksi; default lokal untuk dev, R2/S3 untuk produksi)
    storage_backend: Literal["local", "s3", "r2"] = "local"  # local (dev) | s3 | r2 (Cloudflare R2)
    storage_local_root: str = "./_storage"
    s3_endpoint_url: str | None = None
    s3_bucket: str | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    s3_region: str = "auto"
    s3_public_base_url: str | None = None

    # Alias Cloudflare R2 (docs/08 memakai nama R2_*). Bila STORAGE_BACKEND=r2,
    # nilai R2_* diutamakan dan S3_* dipakai sebagai cadangan.
    r2_endpoint_url: str | None = None
    r2_bucket_name: str | None = None
    r2_access_key_id: str | None = None
    r2_secret_access_key: str | None = None
    r2_public_base_url: str | None = None

    # External AI services — hanya endpoint, tidak ada model di VPS ini.
    # Dua nama env didukung: GPU_RENDER_* (backend/.env, sumber utama) dan
    # AI_RENDER_* (root .env, lama) — GPU_ diutamakan bila keduanya terisi.
    # Gateway Vision untuk asset/reference classifier: default ke 9Router lokal
    # (OpenAI-compatible, model "open1") supaya klasifikasi otomatis jalan
    # out-of-the-box. Timpa dengan ASSET_CLASSIFY_API_URL / VISION_GATEWAY_URL.
    default_vision_gateway_url: str = "http://127.0.0.1:8080/v1/chat/completions"
    default_vision_gateway_model: str = "open1"

    asset_classify_api_url: str | None = None
    asset_classify_api_key: str | None = None
    asset_classify_model: str = "open1"
    asset_classify_auto_fallback: bool = True
    vision_gateway_url: str = "http://127.0.0.1:8080/v1/chat/completions"
    vision_gateway_api_key: str | None = None
    vision_gateway_model: str = "open1"
    # Timeout per upaya Vision (detik, override via env VISION_TIMEOUT_SECONDS).
    # 20s memberi ruang untuk data-URI gambar + model 9Router yang dingin;
    # retry transien (1x) ditangani di vision_gateway agar total tetap bounded.
    vision_timeout_seconds: float = 20.0
    # Fail-open saat Vision mati (override via env VISION_FAIL_OPEN_ON_OUTAGE):
    # True = kandidat tetap masuk katalog (approved) tanpa verifikasi AI;
    # False = perilaku ketat lama (upload pending_unverified, harvest/URL failed).
    vision_fail_open_on_outage: bool = True
    # Circuit breaker Vision (override via env VISION_CIRCUIT_BREAKER_*):
    # buka setelah N gagal transien beruntun, cooldown detik sebelum probe.
    vision_circuit_breaker_seconds: int = 120
    vision_circuit_breaker_threshold: int = 2

    bg_removal_server_enabled: bool = False
    bg_removal_api_url: str | None = None
    bg_removal_api_key: str | None = None
    gpu_render_api_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("GPU_RENDER_API_URL", "AI_RENDER_API_URL"),
    )
    gpu_render_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("GPU_RENDER_API_KEY", "AI_RENDER_API_KEY"),
    )
    lora_training_api_url: str | None = None
    lora_training_api_key: str | None = None
    # Saat True, render selalu memakai MockRenderAdapter (tanpa jaringan/GPU).
    ai_render_force_mock: bool = False
    # Meta AI image provider (muse-image-1.0) untuk generate base kanvas kosong.
    # MODEL_API_KEY wajib di backend/.env; tidak pernah dilog (lihat meta_ai_image).
    model_api_key: str | None = None
    meta_ai_base_url: str = "https://api.meta.ai/v1"
    meta_ai_image_model: str = "muse-image-1.0"
    # Override opsional model render final; kosong = pakai meta_ai_image_model.
    meta_ai_render_model: str | None = None
    # Batas baca Meta AI; 150s aman di bawah proxy_read_timeout Nginx 180s.
    meta_ai_timeout_seconds: float = 150.0
    webhook_hmac_secret: str = "default_secret_for_dev_only"

    jwt_secret: str = "change-me-to-32-random-bytes-hex"
    access_token_ttl_seconds: int = 30 * 24 * 3600

    # OAuth login (Google). Kosong = tombol login Google disembunyikan frontend.
    # Secret hanya lewat env/backend/.env.
    google_client_id: str | None = None
    google_client_secret: str | None = None
    # Basis URL publik untuk redirect_uri OAuth (wajib cocok dengan registrasi
    # aplikasi OAuth di Google).
    public_base_url: str = "https://imaging.apologets.com"

    @field_validator("ai_render_force_mock", mode="before")
    @classmethod
    def _normalize_force_mock(cls, value: Any) -> bool:
        if value is None or value == "":
            return False
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes", "on"}

    @field_validator(
        "bg_removal_api_url",
        "gpu_render_api_url",
        "lora_training_api_url",
        "asset_classify_api_url",
        "vision_gateway_url",
        "model_api_key",
        mode="before",
    )
    @classmethod
    def _normalize_optional_url(cls, value: str | None) -> str | None:
        """"" / None dianggap "tidak dikonfigurasi" — aman untuk VPS tanpa kredensial."""
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator(
        "google_client_id",
        "google_client_secret",
        mode="before",
    )
    @classmethod
    def _normalize_oauth_secret(cls, value: Any) -> str | None:
        """String kosong pada kredensil OAuth berarti provider tidak aktif."""
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("public_base_url")
    @classmethod
    def _validate_public_base_url(cls, value: str) -> str:
        """Basis URL publik wajib http(s); dinormalisasi tanpa trailing slash."""
        parsed = urlparse(value.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(
                f"PUBLIC_BASE_URL tidak valid: {value!r} (wajib http(s)://host)"
            )
        return value.strip().rstrip("/")

    @field_validator("meta_ai_base_url", "meta_ai_image_model", mode="before")
    @classmethod
    def _normalize_meta_ai_value(cls, value: Any, info) -> Any:
        """String kosong pada env Meta AI kembali ke default bawaan."""
        if value is None or (isinstance(value, str) and not value.strip()):
            defaults = {
                "meta_ai_base_url": "https://api.meta.ai/v1",
                "meta_ai_image_model": "muse-image-1.0",
            }
            return defaults.get(info.field_name, value)
        return value

    @field_validator("meta_ai_base_url")
    @classmethod
    def _validate_meta_ai_base_url(cls, value: str) -> str:
        """Base URL Meta AI wajib http(s); dinormalisasi tanpa trailing slash."""
        parsed = urlparse(value.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(
                f"META_AI_BASE_URL tidak valid: {value!r} (wajib http(s)://host[/v1])"
            )
        return value.strip().rstrip("/")

    @field_validator("bg_removal_api_url", "gpu_render_api_url", "lora_training_api_url")
    @classmethod
    def _validate_external_url(cls, value: str | None) -> str | None:
        """URL API eksternal divalidasi formatnya jika berupa URL (memiliki scheme).
        Jika tidak memiliki scheme (contoh: model ID), diizinkan untuk skenario integrasi SDK."""
        if not value:
            return None
        parsed = urlparse(value)
        # Jika ada scheme, wajib http/https
        if parsed.scheme and parsed.scheme not in {"http", "https"}:
            raise ValueError(f"URL API eksternal tidak valid: {value!r} (scheme harus http/https)")

        # Perbaikan: Izinkan slug Replicate (contoh: owner/model:version)
        # Replicate slug format: ^[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+(:[a-f0-9]+)?$
        if not parsed.scheme and not parsed.netloc:
            import re

            slug_pattern = r"^[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+(:[a-f0-9]+)?$"
            if not re.match(slug_pattern, value):
                raise ValueError(f"Format API slug Replicate tidak valid: {value!r}")

        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
