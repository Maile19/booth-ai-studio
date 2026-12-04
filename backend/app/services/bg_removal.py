"""Klien Background Removal EKSTERNAL.

Aturan keras [00]: dilarang menjalankan model AI di VPS ini. Modul ini hanya
mengirim gambar ke API pihak ketiga (BiRefNet / RMBG / fal.ai / endpoint apa pun
yang menerima multipart `image` dan mengembalikan PNG transparan).

Bila kredensial belum diisi (kondisi dev), modul TIDAK menebak-nebak dan TIDAK
menjalankan model lokal: hasilnya `skipped` beserta alasannya.

Semua kegagalan (URL salah, DNS, timeout, 4xx/5xx, respons bukan gambar) dikembalikan
sebagai `failed` — tidak boleh melempar exception ke route, karena route sudah
menyimpan file asli dan exception akan meninggalkan objek orphan.
"""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from app.core.config import settings

TIMEOUT = httpx.Timeout(connect=10.0, read=120.0, write=30.0, pool=10.0)

_MAX_PNG_BYTES = 30 * 1024 * 1024


@dataclass(slots=True)
class BgRemovalResult:
    status: str          # done | skipped | failed
    png_bytes: bytes | None = None
    reason: str | None = None


def _url_is_usable(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


async def remove_background(data: bytes, filename: str, content_type: str) -> BgRemovalResult:
    if not settings.bg_removal_api_url or not settings.bg_removal_api_key:
        return BgRemovalResult(
            status="skipped",
            reason="BG_REMOVAL_API_URL / BG_REMOVAL_API_KEY belum dikonfigurasi",
        )

    # Normalize Replicate slug
    target_url = settings.bg_removal_api_url
    if "/" in target_url and not target_url.startswith("http"):
         target_url = f"https://api.replicate.com/v1/models/{target_url}/predictions"

    if not _url_is_usable(target_url):
        return BgRemovalResult(
            status="failed",
            reason="BG_REMOVAL_API_URL tidak valid (harus URL http/https lengkap)",
        )

    headers = {"Authorization": f"Bearer {settings.bg_removal_api_key}"}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.post(
                target_url,
                headers=headers,
                files={"image": (filename, data, content_type)},
            )
    except httpx.TimeoutException:
        return BgRemovalResult(status="failed", reason="timeout ke API background removal")
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
        return BgRemovalResult(status="failed", reason=f"koneksi ke API gagal: {type(exc).__name__}")
    except Exception as exc:  # noqa: BLE001 - apa pun yang terjadi tidak boleh menjatuhkan upload
        return BgRemovalResult(status="failed", reason=f"error tak terduga: {type(exc).__name__}")

    if response.status_code >= 400:
        return BgRemovalResult(
            status="failed",
            reason=f"API mengembalikan HTTP {response.status_code}",
        )

    content_type_out = response.headers.get("content-type", "")
    if "image" not in content_type_out:
        return BgRemovalResult(
            status="failed",
            reason=f"respons bukan gambar ({content_type_out or 'tanpa content-type'})",
        )

    body = response.content
    if not body:
        return BgRemovalResult(status="failed", reason="respons API kosong")
    if len(body) > _MAX_PNG_BYTES:
        return BgRemovalResult(status="failed", reason="respons API melebihi 30 MB")
    # Validasi isi: provider bisa saja mengembalikan halaman HTML berlabel image/*.
    if not body.startswith(b"\x89PNG\r\n\x1a\n"):
        return BgRemovalResult(status="failed", reason="respons API bukan PNG yang valid")

    return BgRemovalResult(status="done", png_bytes=body)
