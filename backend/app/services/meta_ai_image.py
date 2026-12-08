"""Provider Meta AI `muse-image-1.0` untuk generate base kanvas kosong.

Dipakai SATU jalur: `POST /projects/{id}/apply-reference`. Saat user memilih
referensi (sudut kamera apa pun), modul ini menjalankan pipeline DUA TAHAP
sequential via `POST {META_AI_BASE_URL}/images/edits`:
  * Tahap 1: hapus furnitur/produk/orang/logo DI TEMPAT, kunci sudut kamera
    asli; output = booth kosong PNG dalam sudut asli (tidak dipersist).
  * Tahap 2: re-proyeksi output Tahap 1 menjadi elevasi depan lurus eye-level,
    sinkron dimensi + tipe bukaan proyek; output dipersist ke storage proyek
    via `get_storage().save()`.

Parameter `/images/edits` terverifikasi (Phase 1, live check): `model`,
`prompt`, `output_format="png"`, `size="1792x1024"`. `tool_enablement`
sengaja TIDAK dikirim (bentuk multipart tak berdokumen/efek tak
terverifikasi). Prompt ringkas natural (~410 char/tahap): tanpa injeksi
mentah blueprint/caption hasil panen, tanpa sufiks `Negative:`, tanpa
token `@Image` — Tahap 2 merujuk "the first/second image" secara posisional.

Aturan keras:
  * `MODEL_API_KEY` tidak pernah dilog/dicetak; semua pesan error di-redact.
  * Referensi `.webp` dinormalisasi ke PNG via Pillow sebelum dikirim; output
    Tahap 1 dinormalisasi ulang sebelum masuk Tahap 2. Output API yang masih
    WEBP/JPEG dinormalisasi ke PNG asli (magic-byte) agar tidak terjadi
    re-encode lossy ganda dan file `.png` selalu berisi PNG betulan.
  * Respons `b64_json` maupun signed `url` SELALU diunduh/decode lalu
    disimpan ke storage lokal proyek — URL signed tidak pernah disimpan utuh
    agar kanvas tidak kedaluwarsa.
  * Tahap 2 mengirim DUA gambar (`image` berulang: referensi asli + hasil
    Tahap 1). Bila multi-image ditolak instan (400/422), coba ulang sekali
    dengan kanvas panel ganda single-image (tetap image-conditioned).
  * Similarity gate: bila output Tahap 2 berkorelasi histogram sangat rendah
    terhadap referensi asli (`hist_corr() < 0.20`, indikasi halusinasi acak)
    DAN sisa budget waktu aman, Tahap 2 diulang SEKALI dengan timeout
    per-request eksplisit; output dengan skor tertinggi yang disimpan.
  * Fallback `/images/generations` hanya untuk error endpoint/media yang tidak
    didukung (404/405/415/422), per tahap — dan SELALU dilaporkan via
    `used_text_fallback` (tidak boleh silent). Error auth (401/403) dan
    timeout fail-fast. Budget timeout total dibagi dua tahap
    (lihat split_pass_timeout) agar selalu di bawah proxy_read_timeout
    Nginx 180s.
"""
from __future__ import annotations

import base64
import binascii
import io
import logging
import math
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

import httpx
from PIL import Image

from app.core.config import settings
from app.storage import get_storage

logger = logging.getLogger("booth.meta_ai_image")

DEFAULT_BASE_URL = "https://api.meta.ai/v1"
DEFAULT_MODEL = "muse-image-1.0"

# Sisi terpanjang maksimum PNG yang dikirim ke /images/edits (payload cepat).
MAX_REFERENCE_SIDE_PX = 1536
# Batas unduhan hasil generate / signed URL (25 MB, selaras Nginx).
MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024

# Parameter /images/edits terverifikasi Phase 1 (live check 200 + magic PNG).
# `size` mengunci aspek output (ar 1.75 = aspek referensi), bukan piksel eksak.
EDITS_OUTPUT_FORMAT = "png"
EDITS_SIZE = "1792x1024"
# Similarity gate Tahap 2: retry SEKALI bila skor di bawah ambang DAN
# elapsed < total - 55 (default 150 -> < 95s), agar retry selalu punya
# jendela >= 45s. Ambang 0.20 memisahkan bersih output halusinasi
# (forensik: -0.28..+0.01) dari output baik (>= +0.39, probe >= +0.75).
SIMILARITY_RETRY_THRESHOLD = 0.20
RETRY_HEADROOM_SECONDS = 55.0  # elapsed maksimum = total - headroom ini
RETRY_SAFETY_MARGIN_SECONDS = 10.0  # cadangan persist/overhead pasca-retry

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
_WEBP_MAGIC = b"RIFF"

# Status yang memicu SATU KALI fallback edits -> generations.
_FALLBACK_STATUSES = {404, 405, 415, 422}

# Fragmen spasial ringkas sisi terbuka per tipe bukaan booth (prompt Tahap 2).
BOOTH_TYPE_SPATIAL: dict[str, str] = {
    "inline": "open on the front side only",
    "corner": "open on the front and one side",
    "peninsula": "open on the front and both sides",
    "island": "open on all four sides",
}


class MetaAIError(RuntimeError):
    """Kegagalan provider Meta AI; `detail` sudah aman untuk log (tanpa secret).

    `pass_no` menandai tahap pipeline yang gagal (1 atau 2); None = di luar
    tahap (mis. kunci hilang, referensi invalid) — kompatibel mundur.
    """

    def __init__(
        self,
        detail: str,
        *,
        status_code: int | None = None,
        pass_no: int | None = None,
    ) -> None:
        super().__init__(f"meta-ai: {detail}")
        self.detail = detail
        self.status_code = status_code
        self.pass_no = pass_no


@dataclass(frozen=True, slots=True)
class MetaImageResult:
    """Hasil generate yang siap disimpan ke `Project.base_canvas_url`."""

    image_url: str          # URL storage PERSISTEN (bukan signed URL)
    storage_key: str
    raw_payload_kind: str   # "b64_json" | "url"
    width: int | None = None
    height: int | None = None
    render_time_ms: int = 0
    # True bila salah satu tahap jatuh ke text-only /images/generations.
    # Route wajib menampilkan warning eksplisit (tidak boleh silent).
    used_text_fallback: bool = False
    # True bila mode "both" gagal di Tahap 2 sehingga output Tahap 1
    # (sudut asli, sudah dikosongkan) yang dipersist. Route wajib
    # mengembalikan status "partial" + warning eksplisit.
    partial_pass1_fallback: bool = False


def _redact(text: str | None, secret: str | None) -> str:
    if not text:
        return ""
    if not secret:
        return text[:500]
    return text.replace(secret, "***")[:500]


def _safe_host(url: str) -> str:
    try:
        return urlparse(url).hostname or "<invalid>"
    except ValueError:
        return "<invalid>"


def resolve_meta_config() -> tuple[str, str, str, float] | None:
    """Kembalikan (base_url, api_key, model, timeout) atau None bila tanpa kunci.

    `MODEL_API_KEY` kosong = provider tidak dikonfigurasi; pemanggil wajib
    fallback non-destruktif (pakai referensi mentah), bukan error.
    """
    api_key = (getattr(settings, "model_api_key", None) or "").strip()
    if not api_key:
        return None
    base_url = (getattr(settings, "meta_ai_base_url", None) or DEFAULT_BASE_URL).strip().rstrip("/")
    if not base_url.endswith("/v1"):
        base_url = f"{base_url}/v1"
    model = (getattr(settings, "meta_ai_image_model", None) or DEFAULT_MODEL).strip() or DEFAULT_MODEL
    try:
        timeout = float(getattr(settings, "meta_ai_timeout_seconds", 150.0) or 150.0)
    except (TypeError, ValueError):
        timeout = 150.0
    timeout = max(10.0, min(170.0, timeout))
    return base_url, api_key, model, timeout


def split_pass_timeout(total_timeout: float) -> float:
    """Bagi budget timeout total untuk SATU tahap pipeline (dua tahap sequential).

    `min(75.0, total / 2)` (bawah 5s): default total 150s -> 75s per tahap,
    sehingga Tahap 1 + Tahap 2 (+ overhead normalisasi/persist ~2s) selalu
    di bawah proxy_read_timeout Nginx 180s. Fungsi murni agar mudah diuji.
    """
    try:
        total = float(total_timeout)
    except (TypeError, ValueError):
        total = 150.0
    return max(5.0, min(75.0, total / 2.0))


def _check_image_magic(data: bytes) -> str:
    """Validasi header gambar; kembalikan content-type. Raise bila bukan gambar."""
    if data.startswith(_PNG_MAGIC):
        return "image/png"
    if data.startswith(_JPEG_MAGIC):
        return "image/jpeg"
    if data.startswith(_WEBP_MAGIC) and data[8:12] == b"WEBP":
        return "image/webp"
    raise MetaAIError("payload gambar tidak valid (header PNG/JPEG/WEBP tidak ditemukan)")


def normalize_reference_png(reference_bytes: bytes, *, max_side: int = MAX_REFERENCE_SIDE_PX) -> bytes:
    """Decode referensi (umumnya .webp) menjadi PNG RGB/RGBA bersih untuk /edits.

    Sisi terpanjang dibatasi agar payload multipart tetap cepat. Raise
    `MetaAIError` bila bytes bukan gambar valid.
    """
    try:
        with Image.open(io.BytesIO(reference_bytes)) as img:
            img.load()
            if img.mode in ("RGBA", "LA"):
                converted = img.convert("RGBA")
            elif img.mode == "P" and "transparency" in img.info:
                converted = img.convert("RGBA")
            else:
                converted = img.convert("RGB")
            if max(converted.size) > max_side:
                converted.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            converted.save(buffer, format="PNG", optimize=True)
            return buffer.getvalue()
    except MetaAIError:
        raise
    except Exception as exc:  # noqa: BLE001 - bytes arbitrer dari storage/URL
        raise MetaAIError(f"gambar referensi tidak valid: {exc.__class__.__name__}") from exc


async def load_reference_bytes(image_url: str | None) -> bytes | None:
    """Muat bytes gambar referensi dari URL http(s), path absolut, atau /media/...

    Mengembalikan None (bukan raise) bila tidak dapat dimuat; pemanggil
    memutuskan fallback non-destruktif.
    """
    if not image_url:
        return None
    try:
        if image_url.startswith(("http://", "https://")):
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
                resp = await client.get(image_url)
                resp.raise_for_status()
                data = resp.content
                if len(data) > MAX_DOWNLOAD_BYTES:
                    logger.warning("referensi %s melebihi batas unduh", _safe_host(image_url))
                    return None
                return data
        path = Path(image_url)
        if path.is_file():
            return path.read_bytes()
        if image_url.startswith("/media/"):
            root = Path(settings.storage_local_root).resolve()
            candidate = (root / image_url[len("/media/"):]).resolve()
            if candidate != root and root in candidate.parents and candidate.is_file():
                return candidate.read_bytes()
    except Exception:  # noqa: BLE001 - kegagalan muat = fallback, bukan crash
        logger.warning("gagal memuat bytes referensi %s", image_url[:120], exc_info=True)
    return None


# Blok kunci preservasi bersama: arsitektur & tampilan asli TIDAK BOLEH
# diubah — hanya isi bergerak yang dihapus. Berlaku untuk SEMUA builder
# preprocessing (pass 1, pass 2, front-from-raw).
_PRESERVATION_LOCK = (
    "Preserve the original booth architecture pixel-for-pixel: exact wall "
    "colors, finishes and surface materials, beams, fascia, frames, ceiling, "
    "trusses, partitions and structural columns; exact floor and platform "
    "material, texture and color; exact built-in LED and neon strip positions, "
    "hues, saturation and glow intensity; exact ambient exhibition hall "
    "lighting, exposure, contrast and shadow falloff. Reconstruct only areas "
    "hidden behind removed objects using the exact surrounding color, texture "
    "and shadows. Do not redesign, recolor or re-texture walls or floors; "
    "do not add wood, timber, marble or new finishes; do not brighten or "
    "re-light the scene."
)


def build_pass1_cleanup_prompt(
    *,
    caption: str | None = None,
    category_slug: str | None = None,
    primary_style_slug: str | None = None,
    prompt_blueprint: str | None = None,
    lighting_profile: str | None = None,
) -> str:
    """Prompt Tahap 1: hapus isi DI TEMPAT, kunci sudut kamera asli (tanpa dimensi).

    SEMUA metadata katalog (`caption`, slug style, `prompt_blueprint`,
    `lighting_profile`) diterima demi kompatibilitas pemanggil tetapi
    SENGAJA 100% diabaikan: piksel referensi adalah satu-satunya otoritas
    warna/material/pencahayaan agar tag salah-klasifikasi tak pernah
    me-re-skin booth.
    """
    return (
        "Edit the attached exhibition booth photo in place, keeping the exact "
        "original camera angle, framing, perspective and focal length. Remove "
        "ONLY movable interior and foreground clutter: reception counters, "
        "desks, tables, chairs, stools, sofas, standalone kiosks and racks, "
        "loose products and merchandise, plants, brochures, freestanding "
        "screens and monitors, people and temporary props; replace every "
        "logo, brand name, letter, sign and text with clean blank material "
        "matching its surroundings. "
        f"{_PRESERVATION_LOCK} "
        "Output a clean empty booth in the identical viewpoint. "
        "Photorealistic, no text, no watermark, no extra objects."
    )


def build_pass2_frontview_prompt(
    *,
    booth_width_cm: int,
    booth_length_cm: int,
    booth_height_cm: int,
    booth_type: str,
    caption: str | None = None,
    category_slug: str | None = None,
    primary_style_slug: str | None = None,
    prompt_blueprint: str | None = None,
    lighting_profile: str | None = None,
    layout: str = "multi",
) -> str:
    """Prompt Tahap 2: re-proyeksi ke elevasi depan + spek proyek, referensi ganda.

    `layout="multi"`: dua part gambar (gambar pertama = referensi asli,
    otoritas warna/material/arsitektur; gambar kedua = struktur bersih
    Tahap 1). `layout="dual_panel"`: satu gambar panel ganda (LEFT
    referensi asli, RIGHT struktur bersih); model wajib output SATU elevasi
    depan saja. SEMUA metadata katalog SENGAJA 100% diabaikan: piksel
    gambar adalah satu-satunya otoritas visual.
    """
    spatial = BOOTH_TYPE_SPATIAL.get(
        (booth_type or "").strip().lower(),
        BOOTH_TYPE_SPATIAL["inline"],
    )
    specs = (
        f"{int(booth_width_cm)}cm wide x {int(booth_length_cm)}cm "
        f"deep x {int(booth_height_cm)}cm high, {spatial}"
    )
    tail = (
        f" {_PRESERVATION_LOCK} Empty floor, blank brandless signage. "
        "Photorealistic, no text, no watermark, no extra objects."
    )
    if layout == "dual_panel":
        return (
            "The attached image contains two side-by-side panels. The LEFT "
            "panel is the original booth and the exact authority for its "
            "colors, materials, lighting and fascia design. The RIGHT panel "
            "is the same booth already emptied. Re-project the RIGHT panel "
            "into one straight-on eye-level front elevation: "
            f"{specs}. Output only the single front elevation, never the "
            f"two panels.{tail}"
        )
    return (
        "You receive two images. The first image is the original booth and "
        "the exact authority for its colors, materials, lighting and fascia "
        "design. The second image is the same booth already emptied. "
        "Re-project the second image into one straight-on eye-level front "
        f"elevation: {specs}.{tail}"
    )


def build_frontview_from_raw_prompt(
    *,
    booth_width_cm: int,
    booth_length_cm: int,
    booth_height_cm: int,
    booth_type: str,
    caption: str | None = None,
    category_slug: str | None = None,
    primary_style_slug: str | None = None,
    prompt_blueprint: str | None = None,
    lighting_profile: str | None = None,
) -> str:
    """Prompt mode "front": satu-pass tampak depan dari referensi mentah.

    Hapus isi + re-proyeksi front dalam satu panggilan, untuk referensi
    yang sudah relatif bersih. SEMUA metadata katalog SENGAJA 100%
    diabaikan: piksel gambar adalah satu-satunya otoritas visual.
    """
    spatial = BOOTH_TYPE_SPATIAL.get(
        (booth_type or "").strip().lower(),
        BOOTH_TYPE_SPATIAL["inline"],
    )
    specs = (
        f"{int(booth_width_cm)}cm wide x {int(booth_length_cm)}cm "
        f"deep x {int(booth_height_cm)}cm high, {spatial}"
    )
    return (
        "Edit the attached exhibition booth photo into one straight-on "
        "eye-level front elevation. Remove ONLY movable interior and "
        "foreground clutter: reception counters, desks, tables, chairs, "
        "stools, sofas, standalone kiosks and racks, loose products and "
        "merchandise, plants, brochures, freestanding screens and monitors, "
        "people and temporary props, and replace every logo, brand name, "
        "letter, sign and text with clean blank material matching its "
        "surroundings. "
        f"{_PRESERVATION_LOCK} "
        f"Project: {specs}. Empty floor, blank brandless signage. "
        "Photorealistic, no text, no watermark, no extra objects."
    )


def build_dual_panel(
    left_png: bytes,
    right_png: bytes,
    *,
    panel_height: int = 768,
    max_width: int = 1536,
    divider_px: int = 8,
) -> bytes:
    """Susun kanvas panel ganda (LEFT referensi asli | RIGHT struktur bersih).

    Kedua panel diskala ke tinggi sama lalu seluruh kanvas dibatasi lebar
    `max_width` agar payload multipart tetap dalam budget tahap. Tanpa teks
    baked-in (model bisa menyalinnya ke output); pemisah strip putih saja.
    Raise `MetaAIError` bila input bukan gambar valid.
    """
    try:
        with Image.open(io.BytesIO(left_png)) as left_img, Image.open(io.BytesIO(right_png)) as right_img:
            left_img.load()
            right_img.load()
            left = left_img.convert("RGB")
            right = right_img.convert("RGB")
    except Exception as exc:  # noqa: BLE001 - bytes arbitrer
        raise MetaAIError(f"input dual-panel tidak valid: {exc.__class__.__name__}") from exc

    def _fit(img: Image.Image) -> Image.Image:
        scale = panel_height / max(1, img.size[1])
        width = max(1, round(img.size[0] * scale))
        return img.resize((width, panel_height), Image.Resampling.LANCZOS)

    left, right = _fit(left), _fit(right)
    total = left.size[0] + divider_px + right.size[0]
    if total > max_width:
        scale = (max_width - divider_px) / max(1, left.size[0] + right.size[0])
        new_h = max(1, round(panel_height * scale))
        left = left.resize((max(1, round(left.size[0] * scale)), new_h), Image.Resampling.LANCZOS)
        right = right.resize((max(1, round(right.size[0] * scale)), new_h), Image.Resampling.LANCZOS)
    canvas = Image.new(
        "RGB", (left.size[0] + divider_px + right.size[0], left.size[1]), (255, 255, 255)
    )
    canvas.paste(left, (0, 0))
    canvas.paste(right, (left.size[0] + divider_px, 0))
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def image_magic_kind(data: bytes) -> str:
    """Kembalikan "png" | "jpeg" | "webp" berdasar magic bytes; "unknown" bila asing."""
    if data.startswith(_PNG_MAGIC):
        return "png"
    if data.startswith(_JPEG_MAGIC):
        return "jpeg"
    if data.startswith(_WEBP_MAGIC) and data[8:12] == b"WEBP":
        return "webp"
    return "unknown"


def ensure_png_bytes(data: bytes) -> bytes:
    """Pastikan bytes output API adalah PNG asli.

    PNG dikembalikan apa adanya (tanpa re-encode). WEBP/JPEG dikonversi ke
    PNG via Pillow agar file `.png` tidak pernah berisi bytes lossy dan
    rantai Tahap 1 -> Tahap 2 tidak menumpuk kompresi lossy. Raise
    `MetaAIError` bila bukan gambar valid.
    """
    kind = image_magic_kind(data)
    if kind == "png":
        return data
    if kind not in {"jpeg", "webp"}:
        raise MetaAIError("payload gambar tidak valid (header PNG/JPEG/WEBP tidak ditemukan)")
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            converted = img.convert("RGB")
            buffer = io.BytesIO()
            converted.save(buffer, format="PNG", optimize=True)
            return buffer.getvalue()
    except Exception as exc:  # noqa: BLE001 - bytes arbitrer dari API
        raise MetaAIError(f"konversi output ke PNG gagal: {exc.__class__.__name__}") from exc


def hist_corr(reference_png: bytes, candidate_png: bytes) -> float:
    """Korelasi histogram RGB [-1..1] antara referensi dan kandidat.

    Fungsi murni untuk similarity gate Tahap 2 (cepat, ~ms). Gambar
    di-downscale ke 64x64 agar skor stabil terhadap perbedaan resolusi.
    Mengembalikan 0.0 (fail-closed -> memicu retry berbatas) bila salah
    satu bytes bukan gambar valid.
    """
    try:
        with Image.open(io.BytesIO(reference_png)) as ref_img, Image.open(
            io.BytesIO(candidate_png)
        ) as cand_img:
            ref_img.load()
            cand_img.load()
            hist_ref = ref_img.convert("RGB").resize((64, 64)).histogram()
            hist_cand = cand_img.convert("RGB").resize((64, 64)).histogram()
    except Exception:  # noqa: BLE001 - skor 0.0 = kandidat dianggap drift
        return 0.0
    mean_ref = sum(hist_ref) / len(hist_ref)
    mean_cand = sum(hist_cand) / len(hist_cand)
    numerator = sum(
        (x - mean_ref) * (y - mean_cand) for x, y in zip(hist_ref, hist_cand)
    )
    denominator = math.sqrt(
        sum((x - mean_ref) ** 2 for x in hist_ref)
        * sum((y - mean_cand) ** 2 for y in hist_cand)
    )
    if not denominator:
        return 0.0
    return max(-1.0, min(1.0, numerator / denominator))


def compute_retry_timeout(elapsed_seconds: float, total_seconds: float) -> float | None:
    """Hitung timeout retry Tahap 2, atau None bila sisa budget tak aman.

    Retry hanya diizinkan bila `elapsed < total - 55` (default total 150s
    -> elapsed < 95s) sehingga jendela retry selalu >= 45s. Timeout retry
    = `min(75, total - elapsed - 10)` (margin 10s untuk persist/overhead),
    sehingga total wall-clock selalu < total < 180s Nginx. Fungsi murni.
    """
    try:
        elapsed = float(elapsed_seconds)
        total = float(total_seconds)
    except (TypeError, ValueError):
        return None
    if elapsed < 0 or total <= 0:
        return None
    if elapsed >= total - RETRY_HEADROOM_SECONDS:
        return None
    retry_timeout = min(75.0, total - elapsed - RETRY_SAFETY_MARGIN_SECONDS)
    if retry_timeout < 5.0:
        return None
    return retry_timeout


def _first_data_item(body: Any) -> dict[str, Any] | None:
    if isinstance(body, dict):
        data = body.get("data")
        if isinstance(data, list) and data and isinstance(data[0], dict):
            return data[0]
        if isinstance(data, dict):
            return data
        # Varian shape: {output: [...]}, {image_url: ...}, {b64_json: ...}
        output = body.get("output")
        if isinstance(output, list) and output and isinstance(output[0], dict):
            return output[0]
        if isinstance(body.get("b64_json"), str) or isinstance(body.get("url"), str):
            return body
    return None


async def _download_result_bytes(
    url: str,
    *,
    client: httpx.AsyncClient,
    api_key: str | None = None,
) -> bytes:
    """Unduh signed URL hasil generate dengan batas ukuran + validasi gambar."""
    try:
        resp = await client.get(url, follow_redirects=True)
    except (httpx.TimeoutException, httpx.HTTPError) as exc:
        raise MetaAIError(f"gagal mengunduh hasil generate: {exc.__class__.__name__}") from exc
    if resp.status_code != 200:
        raise MetaAIError(
            f"unduh hasil generate HTTP {resp.status_code}: "
            f"{_redact(resp.text, api_key)}",
            status_code=resp.status_code,
        )
    data = resp.content
    if len(data) > MAX_DOWNLOAD_BYTES:
        raise MetaAIError("hasil generate melebihi batas 25 MB")
    if not data:
        raise MetaAIError("hasil generate kosong")
    _check_image_magic(data)
    return data


async def _extract_result_bytes(
    body: Any,
    *,
    client: httpx.AsyncClient,
    api_key: str | None = None,
) -> tuple[bytes, str]:
    """Ambil bytes gambar dari respons Meta (b64_json atau signed url)."""
    item = _first_data_item(body)
    if item is None:
        raise MetaAIError("respons Meta AI tidak memuat data gambar")
    payload = item.get("b64_json")
    if isinstance(payload, str) and payload.strip():
        try:
            data = base64.b64decode(payload.strip(), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise MetaAIError("payload b64_json Meta AI korup") from exc
        if not data or len(data) > MAX_DOWNLOAD_BYTES:
            raise MetaAIError("payload b64_json Meta AI kosong/melebihi batas")
        _check_image_magic(data)
        return data, "b64_json"
    url = item.get("url") or item.get("image_url")
    if isinstance(url, str) and url.strip():
        data = await _download_result_bytes(url.strip(), client=client, api_key=api_key)
        return data, "url"
    raise MetaAIError("respons Meta AI tanpa b64_json maupun url")


def _client(timeout: float, transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(connect=10.0, read=timeout, write=60.0, pool=10.0),
        transport=transport,
        follow_redirects=False,
    )


async def _post_edits(
    *,
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
    model: str,
    prompt: str,
    images: list[tuple[str, bytes]],
    request_timeout: float | None = None,
) -> httpx.Response:
    """POST multipart /images/edits; part `image` diulang per gambar referensi.

    Konvensi OpenAI-compatible multi-image: `[("image", png1), ("image", png2)]`.
    Urutan part = urutan gambar pertama/kedua di prompt. Field
    `output_format`/`size` terverifikasi Phase 1 (200 + magic PNG asli).
    `request_timeout` (None = default client) = override total-detik untuk
    SATU request ini — dipakai retry similarity gate agar budget 150s ketat.
    """
    files = [("image", (name, data, "image/png")) for name, data in images]
    extra: dict[str, Any] = {}
    if request_timeout is not None:
        extra["timeout"] = httpx.Timeout(
            connect=10.0, read=request_timeout, write=60.0, pool=10.0
        )
    return await client.post(
        f"{base_url}/images/edits",
        headers={"Authorization": f"Bearer {api_key}"},
        data={
            "model": model,
            "prompt": prompt,
            "output_format": EDITS_OUTPUT_FORMAT,
            "size": EDITS_SIZE,
        },
        files=files,
        **extra,
    )


async def _post_generations(
    *,
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
    model: str,
    prompt: str,
) -> httpx.Response:
    """POST JSON /images/generations (fallback darurat; body minimal model+prompt).

    `output_format`/`size` SENGAJA tidak dikirim di sini: keduanya hanya
    terverifikasi pada `/images/edits`, dan jalur fallback tidak boleh
    mengambil risiko 400 akibat field tak terverifikasi.
    """
    return await client.post(
        f"{base_url}/images/generations",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={"model": model, "prompt": prompt},
    )


def _raise_for_status(
    resp: httpx.Response, *, endpoint: str, api_key: str, pass_no: int | None = None
) -> Any:
    if resp.status_code in {200, 201}:
        try:
            return resp.json()
        except ValueError as exc:
            raise MetaAIError(f"{endpoint}: respons bukan JSON", pass_no=pass_no) from exc
    raise MetaAIError(
        f"{endpoint}: HTTP {resp.status_code}: {_redact(resp.text, api_key)}",
        status_code=resp.status_code,
        pass_no=pass_no,
    )


# Status validasi cepat yang memicu retry panel-ganda bila multi-image ditolak.
# Hanya respons HTTP INSTAN (field/part tidak didukung); timeout/jaringan/5xx
# TIDAK PERNAH retry agar budget tahap tidak jebol.
_MULTI_UNSUPPORTED_STATUSES = {400, 422}


async def _run_single_pass(
    *,
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
    model: str,
    prompt: str,
    images: list[tuple[str, bytes]],
    pass_no: int,
    project_id: str,
    dual_panel_retry: tuple[bytes, bytes, str] | None = None,
    request_timeout: float | None = None,
) -> tuple[bytes, str, bool]:
    """Jalankan SATU tahap edits (multipart) + fallback generations + ekstrak bytes.

    `dual_panel_retry=(ref_png, pass1_png, panel_prompt)`: bila request
    multi-image ditolak instan (400/422), susun panel ganda dan coba ulang
    sekali sebagai single-image (tetap image-conditioned, BUKAN text-only).
    `request_timeout`: override timeout per-request (retry similarity gate).

    Mengembalikan (png_bytes_terverifikasi, kind, used_text_fallback).
    Semua kegagalan raise `MetaAIError` bertag `pass_no`.
    """
    label = f"Tahap {pass_no}"
    attempt = "retry" if request_timeout is not None else "utama"
    started = time.perf_counter()
    try:
        resp = await _post_edits(
            client=client, base_url=base_url, api_key=api_key,
            model=model, prompt=prompt, images=images,
            request_timeout=request_timeout,
        )
    except (httpx.TimeoutException, httpx.HTTPError) as exc:
        raise MetaAIError(
            f"/images/edits gagal ({exc.__class__.__name__})", pass_no=pass_no
        ) from exc
    first_status = resp.status_code
    if dual_panel_retry is not None and resp.status_code in _MULTI_UNSUPPORTED_STATUSES:
        ref_png, pass1_png, panel_prompt = dual_panel_retry
        logger.warning(
            "Meta /images/edits multi-image ditolak (HTTP %s) — retry panel ganda | %s | project=%s",
            resp.status_code, label, project_id,
        )
        try:
            panel_png = build_dual_panel(ref_png, pass1_png)
        except MetaAIError as exc:
            exc.pass_no = pass_no
            raise
        try:
            resp = await _post_edits(
                client=client, base_url=base_url, api_key=api_key,
                model=model, prompt=panel_prompt,
                images=[("dual_panel.png", panel_png)],
                request_timeout=request_timeout,
            )
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise MetaAIError(
                f"/images/edits panel ganda gagal ({exc.__class__.__name__})", pass_no=pass_no
            ) from exc
        prompt = panel_prompt
    used_text_fallback = False
    if resp.status_code in _FALLBACK_STATUSES:
        logger.warning(
            "Meta /images/edits tidak didukung (HTTP %s) — fallback generations | %s | model=%s",
            resp.status_code, label, model,
        )
        try:
            resp = await _post_generations(
                client=client, base_url=base_url, api_key=api_key,
                model=model, prompt=prompt,
            )
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise MetaAIError(
                f"/images/generations gagal ({exc.__class__.__name__})", pass_no=pass_no
            ) from exc
        body = _raise_for_status(resp, endpoint="/images/generations", api_key=api_key, pass_no=pass_no)
        used_text_fallback = True
    else:
        # 401/403/timeout/5xx: fail-fast, TANPA fallback.
        body = _raise_for_status(resp, endpoint="/images/edits", api_key=api_key, pass_no=pass_no)
    try:
        image_bytes, kind = await _extract_result_bytes(body, client=client, api_key=api_key)
    except MetaAIError as exc:
        exc.pass_no = pass_no
        raise
    try:
        png_bytes = ensure_png_bytes(image_bytes)
    except MetaAIError as exc:
        exc.pass_no = pass_no
        raise
    latency_s = time.perf_counter() - started
    server_size = body.get("size") if isinstance(body, dict) else None
    logger.info(
        "Meta AI %s ok (%s) | project=%s | http=%s | kind=%s | format=%s | "
        "server_size=%s | %d bytes | %.1fs | text_fallback=%s",
        label, attempt, project_id, first_status, kind,
        image_magic_kind(image_bytes), server_size, len(png_bytes),
        latency_s, used_text_fallback,
    )
    return png_bytes, kind, used_text_fallback


async def _persist_canvas(
    *, project_id: str, image_bytes: bytes, key_prefix: str | None = None
) -> tuple[str, str, int | None, int | None]:
    """Simpan kanvas PNG ke storage proyek; kembalikan (url, key, w, h).

    `key_prefix=None` = perilaku lama (`base_canvas/`); render per-view
    memakai prefix `views/{view}/` agar terpisah dari kanvas master.
    """
    try:
        width: int | None = None
        height: int | None = None
        with Image.open(io.BytesIO(image_bytes)) as img:
            img.load()
            width, height = img.size
    except Exception:  # noqa: BLE001 - dimensi hanya metadata; magic sudah lolos
        width, height = None, None
    storage = get_storage()
    folder = key_prefix or f"projects/{project_id}/base_canvas"
    key = f"{folder}/{uuid.uuid4().hex}.png"
    image_url = await storage.save(key, image_bytes, "image/png")
    return image_url, key, width, height


async def _gate_final_output(
    *,
    reference_png: bytes,
    image_bytes: bytes,
    kind: str,
    used_fallback: bool,
    started: float,
    timeout: float,
    project_id: str,
    pass_label: str,
    rerun: Callable[[float], Awaitable[tuple[bytes, str, bool]]],
) -> tuple[bytes, str, bool, float, bool]:
    """Similarity gate generik: SATU retry bila output drift berat.

    Mengembalikan (bytes, kind, fallback, skor, drift_retry). Skor tertinggi
    menang; retry yang gagal TIDAK menggugurkan output utama yang sudah ada.
    """
    score = hist_corr(reference_png, image_bytes)
    elapsed = time.perf_counter() - started
    retry_timeout = (
        compute_retry_timeout(elapsed, timeout)
        if score < SIMILARITY_RETRY_THRESHOLD
        else None
    )
    drift_retry = False
    if retry_timeout is None:
        return image_bytes, kind, used_fallback, score, drift_retry
    logger.warning(
        "Meta AI similarity gate | project=%s | histCorr=%.3f < %.2f | "
        "elapsed=%.1fs | retry %s sekali (timeout=%.0fs)",
        project_id, score, SIMILARITY_RETRY_THRESHOLD,
        elapsed, pass_label, retry_timeout,
    )
    try:
        retry_bytes, retry_kind, fb_retry = await rerun(retry_timeout)
    except MetaAIError as exc:
        logger.warning(
            "Meta AI retry %s gagal (%s) — output utama dipakai | project=%s",
            pass_label, exc.detail, project_id,
        )
        return image_bytes, kind, used_fallback, score, drift_retry
    drift_retry = True
    retry_score = hist_corr(reference_png, retry_bytes)
    retry_wins = retry_score > score
    first_score = score
    if retry_wins:
        image_bytes, kind, used_fallback, score = (
            retry_bytes, retry_kind, fb_retry, retry_score,
        )
    logger.info(
        "Meta AI similarity gate selesai | project=%s | "
        "skor_utama=%.3f vs retry=%.3f | dipakai=%s",
        project_id, first_score, retry_score,
        "retry" if retry_wins else "utama",
    )
    return image_bytes, kind, used_fallback, score, drift_retry


async def generate_empty_booth(
    *,
    reference_bytes: bytes,
    project_id: str,
    booth_width_cm: int,
    booth_length_cm: int,
    booth_height_cm: int,
    booth_type: str,
    caption: str | None = None,
    category_slug: str | None = None,
    primary_style_slug: str | None = None,
    prompt_blueprint: str | None = None,
    lighting_profile: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    mode: str = "both",
) -> MetaImageResult:
    """Generate booth kosong via muse-image-1.0 lalu persist ke storage.

    Mode:
      * "empty": Tahap 1 saja (bersihkan isi, sudut asli dipertahankan).
      * "front": satu-pass tampak depan langsung dari referensi mentah.
      * "both" (default): sekuensial Tahap 1 -> Tahap 2. Bila Tahap 2
        gagal setelah Tahap 1 sukses, output Tahap 1 dipersist sebagai
        fallback parsial (`partial_pass1_fallback=True`) alih-alih hilang.

    Raise `MetaAIError` (tanpa secret, bertag `pass_no`) untuk kegagalan
    fatal: auth, timeout Tahap 1, HTTP error, payload korup. Pemanggil
    (`apply-reference`) wajib fallback non-destruktif — tidak pernah 5xx
    ke user akibat provider.
    """
    if mode not in ("empty", "front", "both"):
        raise MetaAIError(f"mode preprocessing tidak dikenal: {mode!r}")
    config = resolve_meta_config()
    if config is None:
        raise MetaAIError("MODEL_API_KEY belum dikonfigurasi")
    base_url, api_key, model, timeout = config
    pass_timeout = split_pass_timeout(timeout)

    try:
        reference_png = normalize_reference_png(reference_bytes)
    except MetaAIError as exc:
        exc.pass_no = 1
        raise
    style_kwargs = dict(
        caption=caption,
        category_slug=category_slug,
        primary_style_slug=primary_style_slug,
        prompt_blueprint=prompt_blueprint,
        lighting_profile=lighting_profile,
    )

    started = time.perf_counter()
    partial_pass1_fallback = False
    try:
        async with _client(pass_timeout, transport) as client:
            call = dict(
                client=client, base_url=base_url, api_key=api_key,
                model=model, project_id=project_id,
            )
            if mode == "empty":
                prompt1 = build_pass1_cleanup_prompt(**style_kwargs)
                image_bytes, kind, fb = await _run_single_pass(
                    **call, prompt=prompt1,
                    images=[("reference.png", reference_png)],
                    pass_no=1,
                )

                async def _rerun_empty(request_timeout: float):
                    return await _run_single_pass(
                        **call, prompt=prompt1,
                        images=[("reference.png", reference_png)],
                        pass_no=1, request_timeout=request_timeout,
                    )

                image_bytes, kind, fb, score, drift_retry = await _gate_final_output(
                    reference_png=reference_png, image_bytes=image_bytes,
                    kind=kind, used_fallback=fb, started=started,
                    timeout=timeout, project_id=project_id,
                    pass_label="Tahap 1", rerun=_rerun_empty,
                )
                used_text_fallback = bool(fb)
            elif mode == "front":
                prompt_front = build_frontview_from_raw_prompt(
                    booth_width_cm=booth_width_cm,
                    booth_length_cm=booth_length_cm,
                    booth_height_cm=booth_height_cm,
                    booth_type=booth_type,
                    **style_kwargs,
                )
                image_bytes, kind, fb = await _run_single_pass(
                    **call, prompt=prompt_front,
                    images=[("reference.png", reference_png)],
                    pass_no=2,
                )

                async def _rerun_front(request_timeout: float):
                    return await _run_single_pass(
                        **call, prompt=prompt_front,
                        images=[("reference.png", reference_png)],
                        pass_no=2, request_timeout=request_timeout,
                    )

                image_bytes, kind, fb, score, drift_retry = await _gate_final_output(
                    reference_png=reference_png, image_bytes=image_bytes,
                    kind=kind, used_fallback=fb, started=started,
                    timeout=timeout, project_id=project_id,
                    pass_label="front-view", rerun=_rerun_front,
                )
                used_text_fallback = bool(fb)
            else:
                prompt1 = build_pass1_cleanup_prompt(**style_kwargs)
                prompt2 = build_pass2_frontview_prompt(
                    booth_width_cm=booth_width_cm,
                    booth_length_cm=booth_length_cm,
                    booth_height_cm=booth_height_cm,
                    booth_type=booth_type,
                    layout="multi",
                    **style_kwargs,
                )
                prompt2_panel = build_pass2_frontview_prompt(
                    booth_width_cm=booth_width_cm,
                    booth_length_cm=booth_length_cm,
                    booth_height_cm=booth_height_cm,
                    booth_type=booth_type,
                    layout="dual_panel",
                    **style_kwargs,
                )
                # --- Tahap 1: cleanup in-place (sudut asli dikunci). ---
                pass1_bytes, _, fb1 = await _run_single_pass(
                    **call, prompt=prompt1,
                    images=[("reference.png", reference_png)],
                    pass_no=1,
                )
                # --- Tahap 2: re-proyeksi dengan referensi ganda. ---
                try:
                    pass1_png = normalize_reference_png(pass1_bytes)
                except MetaAIError as exc:
                    exc.pass_no = 1
                    raise
                pass2_images = [
                    ("image1_original_reference.png", reference_png),
                    ("image2_cleaned_structure.png", pass1_png),
                ]
                try:
                    image_bytes, kind, fb2 = await _run_single_pass(
                        **call, prompt=prompt2,
                        images=pass2_images,
                        pass_no=2,
                        dual_panel_retry=(reference_png, pass1_png, prompt2_panel),
                    )
                except MetaAIError as exc:
                    if exc.pass_no != 2:
                        raise
                    # Safeguard: Tahap 1 sudah sukses — persist hasilnya
                    # sebagai fallback parsial alih-alih kehilangan semua.
                    logger.warning(
                        "Meta AI Tahap 2 gagal (%s) — fallback parsial Tahap 1 dipakai | project=%s",
                        exc.detail, project_id,
                    )
                    image_bytes, kind = pass1_bytes, "b64_json"
                    score = hist_corr(reference_png, image_bytes)
                    drift_retry = False
                    used_text_fallback = bool(fb1)
                    partial_pass1_fallback = True
                else:

                    async def _rerun_pass2(request_timeout: float):
                        return await _run_single_pass(
                            **call, prompt=prompt2,
                            images=pass2_images,
                            pass_no=2,
                            dual_panel_retry=(reference_png, pass1_png, prompt2_panel),
                            request_timeout=request_timeout,
                        )

                    image_bytes, kind, fb2, score, drift_retry = await _gate_final_output(
                        reference_png=reference_png, image_bytes=image_bytes,
                        kind=kind, used_fallback=fb2, started=started,
                        timeout=timeout, project_id=project_id,
                        pass_label="Tahap 2", rerun=_rerun_pass2,
                    )
                    used_text_fallback = bool(fb1 or fb2)
    except MetaAIError:
        raise
    except Exception as exc:  # noqa: BLE001 - kontrak: selalu MetaAIError ke pemanggil
        raise MetaAIError(f"error tak terduga: {exc.__class__.__name__}") from exc

    image_url, key, width, height = await _persist_canvas(
        project_id=project_id, image_bytes=image_bytes
    )

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    logger.info(
        "Meta AI base canvas ok (%s) | project=%s | model=%s | kind=%s | "
        "%dms | %dx%s | histCorr=%.3f | drift_retry=%s | text_fallback=%s | partial=%s",
        mode, project_id, model, kind, elapsed_ms, width or 0, height or 0,
        score, drift_retry, used_text_fallback, partial_pass1_fallback,
    )
    return MetaImageResult(
        image_url=image_url,
        storage_key=key,
        raw_payload_kind=kind,
        width=width,
        height=height,
        render_time_ms=elapsed_ms,
        used_text_fallback=used_text_fallback,
        partial_pass1_fallback=partial_pass1_fallback,
    )


# ---------------------------------------------------------------------------
# Render per-view multi-viewport (POST /projects/{id}/views/{view}/render).
#
# Satu-pass `/images/edits` dengan N gambar referensi (semua view yang sudah
# `rendered`, master TERLEBIH DULU) + instruksi kamera per sudut. Konsistensi
# arsitektur/material/pencahayaan diwariskan dari gambar referensi — prompt
# TIDAK menyuntik metadata katalog (aturan yang sama dengan preprocessing).
# ---------------------------------------------------------------------------

# Instruksi kamera natural per sudut pandang target.
VIEW_RENDER_CAMERA: dict[str, str] = {
    "front": "a straight-on eye-level front elevation",
    "angle": "a three-quarter corner perspective view at eye level, showing the front and one open side",
    "side": "a straight-on eye-level lateral side elevation",
    "top": "a clean orthographic bird's-eye top-down floorplan view of the empty booth shell",
}

# Batas panjang catatan kustom user per view (prompt AI + penyimpanan state).
MAX_VIEW_PROMPT_CHARS = 1000


def sanitize_view_prompt(prompt: str | None) -> str:
    """Rapikan catatan kustom user: strip, padatkan spasi, batasi 1000 char."""
    if not prompt or not isinstance(prompt, str):
        return ""
    collapsed = " ".join(prompt.split())
    return collapsed[:MAX_VIEW_PROMPT_CHARS]


def build_view_render_prompt(
    *,
    view: str,
    booth_width_cm: int,
    booth_length_cm: int,
    booth_height_cm: int,
    booth_type: str,
    custom_prompt: str | None = None,
    ref_count: int = 1,
) -> str:
    """Prompt render per-view: N referensi -> satu sudut kamera target.

    Gambar PERTAMA adalah view master (otoritas warna/material/arsitektur).
    `custom_prompt` (catatan user per view, opsional) ditempel apa adanya
    setelah dibersihkan — tanpa injeksi metadata katalog apa pun.
    """
    if view not in VIEW_RENDER_CAMERA:
        raise MetaAIError(f"view render tidak dikenal: {view!r}")
    spatial = BOOTH_TYPE_SPATIAL.get(
        (booth_type or "").strip().lower(),
        BOOTH_TYPE_SPATIAL["inline"],
    )
    specs = (
        f"{int(booth_width_cm)}cm wide x {int(booth_length_cm)}cm "
        f"deep x {int(booth_height_cm)}cm high, {spatial}"
    )
    count = max(1, int(ref_count))
    if count == 1:
        refs = (
            "You receive one rendered view of an empty exhibition booth. "
            "This image is the exact authority for its colors, materials, "
            "lighting and architectural design."
        )
    else:
        refs = (
            f"You receive {count} rendered views of the same empty exhibition "
            "booth. The first image is the primary rendered view and the "
            "exact authority for its colors, materials, lighting and "
            "architectural design; the other images show the same booth from "
            "different angles for structural consistency."
        )
    custom = sanitize_view_prompt(custom_prompt)
    custom_sentence = f" Additional direction: {custom}." if custom else ""
    return (
        f"{refs} Re-project them into {VIEW_RENDER_CAMERA[view]}: {specs}. "
        f"{_PRESERVATION_LOCK} Empty floor, blank brandless signage."
        f"{custom_sentence} "
        "Photorealistic, no text, no watermark, no extra objects."
    )


async def generate_view_render(
    *,
    reference_pngs: list[bytes],
    view: str,
    project_id: str,
    booth_width_cm: int,
    booth_length_cm: int,
    booth_height_cm: int,
    booth_type: str,
    custom_prompt: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> MetaImageResult:
    """Render SATU viewport via muse-image-1.0 lalu persist ke storage.

    `reference_pngs[0]` WAJIB view master (jangkar similarity gate).
    Satu-pass + similarity gate generik + persist `views/{view}/`.
    Raise `MetaAIError` untuk semua kegagalan fatal (pemanggil wajib
    fallback non-destruktif: TIDAK menimpa state view). `used_text_fallback`
    dilaporkan apa adanya — pemanggil (route views) memperlakukannya
    sebagai GAGAL karena konsistensi visual hilang.
    """
    if view not in VIEW_RENDER_CAMERA:
        raise MetaAIError(f"view render tidak dikenal: {view!r}")
    if not reference_pngs:
        raise MetaAIError("render view butuh minimal satu gambar referensi")
    config = resolve_meta_config()
    if config is None:
        raise MetaAIError("MODEL_API_KEY belum dikonfigurasi")
    base_url, api_key, model, timeout = config

    normalized: list[bytes] = []
    for raw in reference_pngs:
        try:
            normalized.append(normalize_reference_png(raw))
        except MetaAIError as exc:
            exc.pass_no = 1
            raise
    master_png = normalized[0]
    prompt = build_view_render_prompt(
        view=view,
        booth_width_cm=booth_width_cm,
        booth_length_cm=booth_length_cm,
        booth_height_cm=booth_height_cm,
        booth_type=booth_type,
        custom_prompt=custom_prompt,
        ref_count=len(normalized),
    )
    images = [
        (f"view_ref{i + 1}.png", png) for i, png in enumerate(normalized)
    ]

    started = time.perf_counter()
    try:
        async with _client(timeout, transport) as client:
            call = dict(
                client=client, base_url=base_url, api_key=api_key,
                model=model, project_id=project_id,
            )
            image_bytes, kind, fb = await _run_single_pass(
                **call, prompt=prompt, images=images, pass_no=1,
            )

            async def _rerun_view(request_timeout: float):
                return await _run_single_pass(
                    **call, prompt=prompt, images=images, pass_no=1,
                    request_timeout=request_timeout,
                )

            image_bytes, kind, fb, score, drift_retry = await _gate_final_output(
                reference_png=master_png, image_bytes=image_bytes,
                kind=kind, used_fallback=fb, started=started,
                timeout=timeout, project_id=project_id,
                pass_label=f"view-{view}", rerun=_rerun_view,
            )
    except MetaAIError:
        raise
    except Exception as exc:  # noqa: BLE001 - kontrak: selalu MetaAIError ke pemanggil
        raise MetaAIError(f"error tak terduga: {exc.__class__.__name__}") from exc

    image_url, key, width, height = await _persist_canvas(
        project_id=project_id, image_bytes=image_bytes,
        key_prefix=f"projects/{project_id}/views/{view}",
    )

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    logger.info(
        "Meta AI view render ok (%s) | project=%s | model=%s | kind=%s | "
        "refs=%d | %dms | %dx%s | histCorr=%.3f | drift_retry=%s | text_fallback=%s",
        view, project_id, model, kind, len(normalized), elapsed_ms,
        width or 0, height or 0, score, drift_retry, bool(fb),
    )
    return MetaImageResult(
        image_url=image_url,
        storage_key=key,
        raw_payload_kind=kind,
        width=width,
        height=height,
        render_time_ms=elapsed_ms,
        used_text_fallback=bool(fb),
    )
