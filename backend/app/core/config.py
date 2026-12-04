"""Konfigurasi terpusat. Semua rahasia lewat environment / .env, tidak pernah hardcoded."""
from functools import lru_cache
from typing import Literal
from urllib.parse import urlparse

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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

    # External AI services — hanya endpoint, tidak ada model di VPS ini
    bg_removal_api_url: str | None = None
    bg_removal_api_key: str | None = None
    gpu_render_api_url: str | None = None
    gpu_render_api_key: str | None = None
    lora_training_api_url: str | None = None
    gpu_render_api_key: str | None = None
    lora_training_api_url: str | None = None
    lora_training_api_key: str | None = None
    webhook_hmac_secret: str = "default_secret_for_dev_only"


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
