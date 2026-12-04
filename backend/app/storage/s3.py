"""Backend storage S3-compatible (Cloudflare R2 / AWS S3 / MinIO eksternal)."""
from __future__ import annotations

from app.storage.base import StorageBackend


class S3Storage(StorageBackend):
    name = "s3"

    def __init__(
        self,
        bucket: str,
        endpoint_url: str | None,
        access_key_id: str | None,
        secret_access_key: str | None,
        region: str,
        public_base_url: str | None = None,
    ) -> None:
        import boto3  # import lokal: boto3 hanya dibutuhkan saat backend s3 aktif

        if not bucket:
            raise ValueError("S3_BUCKET / R2_BUCKET_NAME wajib diisi saat STORAGE_BACKEND=s3|r2")

        base = (public_base_url or "").rstrip("/")
        if not base and endpoint_url:
            # R2/S3/MinIO gaya path-style: <endpoint>/<bucket>/<key>
            base = endpoint_url.rstrip("/")
        if not base:
            raise ValueError(
                "S3_PUBLIC_BASE_URL (atau S3_ENDPOINT_URL) wajib diisi agar URL aset bisa dibentuk; "
                "tanpa itu frontend tidak bisa memuat media dari object storage."
            )

        self._bucket = bucket
        self._public_base_url = base
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            region_name=region,
        )

    async def save(self, key: str, data: bytes, content_type: str) -> str:
        import anyio

        def _put() -> None:
            self._client.put_object(
                Bucket=self._bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
            )

        await anyio.to_thread.run_sync(_put)
        return self.public_url(key)

    async def delete(self, key: str) -> None:
        import anyio

        await anyio.to_thread.run_sync(
            lambda: self._client.delete_object(Bucket=self._bucket, Key=key)
        )

    def public_url(self, key: str) -> str:
        return f"{self._public_base_url}/{self._bucket}/{key}"

    def key_from_url(self, url: str) -> str | None:
        prefix = f"{self._public_base_url}/{self._bucket}/"
        if not url or not url.startswith(prefix):
            return None
        key = url[len(prefix):]
        return key or None
