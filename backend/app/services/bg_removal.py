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

import asyncio
import base64
from dataclasses import dataclass
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.config import settings

TIMEOUT = httpx.Timeout(connect=10.0, read=120.0, write=30.0, pool=10.0)

_MAX_PNG_BYTES = 30 * 1024 * 1024
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_REPLICATE_ACTIVE_STATUSES = {"starting", "processing"}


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


def _is_replicate_predictions_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return (host == "replicate.com" or host.endswith(".replicate.com")) and "/predictions" in parsed.path


def _extract_replicate_output_url(body: dict[str, Any]) -> str | None:
    output = body.get("output")
    if isinstance(output, str) and output.strip():
        return output.strip()
    if isinstance(output, list):
        for item in output:
            if isinstance(item, str) and item.strip():
                return item.strip()
    return None


def _validate_png_bytes(body: bytes, content_type_out: str = "image/png") -> BgRemovalResult:
    ct = content_type_out.lower()
    if ct and "image" not in ct and "octet-stream" not in ct:
        return BgRemovalResult(
            status="failed",
            reason=f"respons bukan gambar ({content_type_out})",
        )
    if not body:
        return BgRemovalResult(status="failed", reason="respons API kosong")
    if len(body) > _MAX_PNG_BYTES:
        return BgRemovalResult(status="failed", reason="respons API melebihi 30 MB")
    # Validasi isi: provider bisa saja mengembalikan halaman HTML berlabel image/*.
    if not body.startswith(_PNG_MAGIC):
        return BgRemovalResult(status="failed", reason="respons API bukan PNG yang valid")
    return BgRemovalResult(status="done", png_bytes=body)


async def _remove_background_replicate(
    client: httpx.AsyncClient,
    target_url: str,
    api_key: str,
    data: bytes,
    content_type: str,
    *,
    max_poll_seconds: float,
    poll_interval: float,
) -> BgRemovalResult:
    encoded = base64.b64encode(data).decode("ascii")
    mime = (content_type or "image/png").split(";")[0].strip() or "image/png"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Prefer": "wait=60",
    }
    response = await client.post(
        target_url,
        headers=headers,
        json={"input": {"image": f"data:{mime};base64,{encoded}"}},
    )
    if response.status_code >= 400:
        return BgRemovalResult(
            status="failed",
            reason=f"API mengembalikan HTTP {response.status_code}",
        )

    try:
        prediction = response.json()
    except ValueError:
        return BgRemovalResult(status="failed", reason="respons Replicate bukan JSON yang valid")

    if not isinstance(prediction, dict):
        return BgRemovalResult(status="failed", reason="format respons Replicate tidak valid")

    pred_status = str(prediction.get("status") or "").lower()
    deadline = time.monotonic() + max_poll_seconds
    poll_headers = {"Authorization": f"Bearer {api_key}"}

    while pred_status in _REPLICATE_ACTIVE_STATUSES:
        urls = prediction.get("urls")
        poll_url = urls.get("get") if isinstance(urls, dict) else None
        if not isinstance(poll_url, str) or not _url_is_usable(poll_url):
            pred_id = prediction.get("id")
            if isinstance(pred_id, str) and pred_id.strip():
                poll_url = f"https://api.replicate.com/v1/predictions/{pred_id.strip()}"
            else:
                return BgRemovalResult(status="failed", reason="URL polling Replicate tidak tersedia")

        if time.monotonic() >= deadline:
            return BgRemovalResult(status="failed", reason="timeout menunggu prediksi background removal")

        await asyncio.sleep(poll_interval)
        poll_res = await client.get(poll_url, headers=poll_headers)
        if poll_res.status_code >= 400:
            return BgRemovalResult(
                status="failed",
                reason=f"polling Replicate mengembalikan HTTP {poll_res.status_code}",
            )
        try:
            prediction = poll_res.json()
        except ValueError:
            return BgRemovalResult(status="failed", reason="respons polling Replicate bukan JSON yang valid")
        if not isinstance(prediction, dict):
            return BgRemovalResult(status="failed", reason="format respons polling Replicate tidak valid")
        pred_status = str(prediction.get("status") or "").lower()

    if pred_status and pred_status != "succeeded":
        err_msg = prediction.get("error")
        detail = f": {err_msg}" if isinstance(err_msg, str) and err_msg.strip() else ""
        return BgRemovalResult(
            status="failed",
            reason=f"prediksi Replicate berstatus {pred_status}{detail}",
        )

    output_url = _extract_replicate_output_url(prediction)
    if not output_url or not _url_is_usable(output_url):
        return BgRemovalResult(status="failed", reason="output URL Replicate tidak ditemukan")

    dl_res = await client.get(output_url, follow_redirects=True)
    if dl_res.status_code >= 400:
        return BgRemovalResult(
            status="failed",
            reason=f"unduh hasil PNG mengembalikan HTTP {dl_res.status_code}",
        )
    return _validate_png_bytes(dl_res.content, dl_res.headers.get("content-type", ""))


async def remove_background(
    data: bytes,
    filename: str,
    content_type: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    max_poll_seconds: float = 90.0,
    poll_interval: float = 1.0,
) -> BgRemovalResult:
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
        async with httpx.AsyncClient(timeout=TIMEOUT, transport=transport) as client:
            if _is_replicate_predictions_url(target_url):
                return await _remove_background_replicate(
                    client,
                    target_url,
                    settings.bg_removal_api_key,
                    data,
                    content_type,
                    max_poll_seconds=max_poll_seconds,
                    poll_interval=poll_interval,
                )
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

    return _validate_png_bytes(response.content, content_type_out)
