"""Factory storage: satu titik pindah dari lokal ke R2/S3.

Fail-closed: konfigurasi yang tidak dikenal TIDAK diam-diam jatuh ke backend lokal,
karena itu akan melanggar aturan [00] (media produksi wajib di object storage eksternal).
"""
from __future__ import annotations

from functools import lru_cache

from app.core.config import settings
from app.storage.base import StorageBackend


@lru_cache
def get_storage() -> StorageBackend:
    backend = (settings.storage_backend or "").strip().lower()

    if backend in {"s3", "r2"}:
        from app.storage.s3 import S3Storage

        # Cloudflare R2 adalah S3-compatible: backend yang sama, nama env berbeda.
        if backend == "r2":
            bucket = settings.r2_bucket_name or settings.s3_bucket or ""
            endpoint_url = settings.r2_endpoint_url or settings.s3_endpoint_url
            access_key_id = settings.r2_access_key_id or settings.s3_access_key_id
            secret_access_key = settings.r2_secret_access_key or settings.s3_secret_access_key
            public_base_url = settings.r2_public_base_url or settings.s3_public_base_url
        else:
            bucket = settings.s3_bucket or ""
            endpoint_url = settings.s3_endpoint_url
            access_key_id = settings.s3_access_key_id
            secret_access_key = settings.s3_secret_access_key
            public_base_url = settings.s3_public_base_url

        return S3Storage(
            bucket=bucket,
            endpoint_url=endpoint_url,
            access_key_id=access_key_id,
            secret_access_key=secret_access_key,
            region=settings.s3_region,
            public_base_url=public_base_url,
        )

    if backend == "local":
        if settings.environment.lower() in {"production", "prod"}:
            raise RuntimeError(
                "STORAGE_BACKEND=local ditolak di environment produksi: media wajib disimpan "
                "di object storage eksternal (R2/S3/MinIO). Set STORAGE_BACKEND=s3."
            )
        from app.storage.local import LocalStorage

        return LocalStorage(root=settings.storage_local_root, url_prefix="/media")

    raise ValueError(
        f"STORAGE_BACKEND tidak dikenal: {settings.storage_backend!r} (pilih 'local' atau 's3')"
    )
