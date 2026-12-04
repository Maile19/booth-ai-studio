"""Backend storage lokal — HANYA untuk development.

Produksi wajib `STORAGE_BACKEND=s3` (Cloudflare R2 / S3 / MinIO eksternal).
"""
from __future__ import annotations

import anyio
from pathlib import Path

from app.storage.base import StorageBackend


class LocalStorage(StorageBackend):
    name = "local"

    def __init__(self, root: str, url_prefix: str = "/media") -> None:
        self._root = Path(root).resolve()
        self._url_prefix = url_prefix.rstrip("/")
        self._root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        target = (self._root / key).resolve()
        if target != self._root and self._root not in target.parents:
            raise ValueError("path traversal terdeteksi pada storage key")
        return target

    async def save(self, key: str, data: bytes, content_type: str) -> str:
        path = self._path(key)

        def _write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

        await anyio.to_thread.run_sync(_write)
        return self.public_url(key)

    async def delete(self, key: str) -> None:
        path = self._path(key)

        def _unlink() -> None:
            path.unlink(missing_ok=True)

        await anyio.to_thread.run_sync(_unlink)

    def public_url(self, key: str) -> str:
        return f"{self._url_prefix}/{key}"

    def key_from_url(self, url: str) -> str | None:
        if not url:
            return None
        prefix = f"{self._url_prefix}/"
        if not url.startswith(prefix):
            return None
        key = url[len(prefix):]
        return key or None
