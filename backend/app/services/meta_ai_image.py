"""Provider Meta AI `muse-image-1.0` untuk generate base kanvas kosong.

Dipakai SATU jalur: `POST /projects/{id}/apply-reference`. Saat user memilih
referensi (sudut kamera apa pun), modul ini menjalankan pipeline DUA TAHAP
sequential via `POST {META_AI_BASE_URL}/images/edits`:
  * Tahap 1: hapus furnitur/produk/orang/logo DI TEMPAT, kunci sudut kamera
    asli; output = booth kosong PNG dalam sudut asli (tidak dipersist).
  * Tahap 2: re-proyeksi output Tahap 1 menjadi elevasi depan lurus eye-level,
    sinkron dimensi + tipe bukaan proyek; output dipersist ke storage proyek
    via `get_storage().save()`.

Aturan keras:
  * `MODEL_API_KEY` tidak pernah dilog/dicetak; semua pesan error di-redact.
  * Referensi `.webp` dinormalisasi ke PNG via Pillow sebelum dikirim; output
    Tahap 1 dinormalisasi ulang sebelum masuk Tahap 2.
  * Respons `b64_json` maupun signed `url` SELALU diunduh/decode lalu
    disimpan ke storage lokal proyek — URL signed tidak pernah disimpan utuh
    agar kanvas tidak kedaluwarsa.
  * Tahap 2 mengirim DUA gambar (`image` berulang: referensi asli + hasil
    Tahap 1). Bila multi-image ditolak instan (400/422), coba ulang sekali
    dengan kanvas panel ganda single-image (tetap image-conditioned).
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
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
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

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
_WEBP_MAGIC = b"RIFF"

# Status yang memicu SATU KALI fallback edits -> generations.
_FALLBACK_STATUSES = {404, 405, 415, 422}

# Deskripsi spasial sisi terbuka vs berdinding per tipe bukaan booth.
BOOTH_TYPE_SPATIAL: dict[str, str] = {
    "inline": "Inline booth type: open on the FRONT side only; left, right, and back sides are walled",
    "corner": "Corner booth type: open on the FRONT and ONE SIDE; the other side and back are walled",
    "peninsula": "Peninsula booth type: open on the FRONT and BOTH SIDES; only the back side is walled",
    "island": "Island booth type: open on ALL FOUR sides with no perimeter walls; freestanding structure only",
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


def _style_line(
    *,
    caption: str | None = None,
    category_slug: str | None = None,
    primary_style_slug: str | None = None,
    prompt_blueprint: str | None = None,
    lighting_profile: str | None = None,
) -> str:
    """Fragmen DNA gaya referensi yang dipakai bersama kedua prompt tahap."""
    style_bits = [bit for bit in (primary_style_slug, category_slug) if bit]
    line = f"Reference style cues: {', '.join(style_bits)}. " if style_bits else ""
    if caption:
        line += f"Reference caption: {caption.strip()[:300]}. "
    if prompt_blueprint:
        line += f"Reference visual blueprint: {prompt_blueprint.strip()[:600]}. "
    if lighting_profile:
        line += f"Reference lighting ambiance: {lighting_profile.strip()[:200]}. "
    return line


def build_pass1_cleanup_prompt(
    *,
    caption: str | None = None,
    category_slug: str | None = None,
    primary_style_slug: str | None = None,
    prompt_blueprint: str | None = None,
    lighting_profile: str | None = None,
) -> str:
    """Prompt Tahap 1: hapus isi DI TEMPAT, kunci sudut kamera asli (tanpa dimensi)."""
    style_line = _style_line(
        caption=caption,
        category_slug=category_slug,
        primary_style_slug=primary_style_slug,
        prompt_blueprint=prompt_blueprint,
        lighting_profile=lighting_profile,
    )
    return (
        "Edit the attached exhibition booth photo IN PLACE. Remove 100% of movable "
        "interior items: tables, chairs, counters, display products and merchandise, "
        "racks, brochures, loose screens, props, people, staff and visitors, and ALL "
        "third-party logos and text. Reconstruct the emptied areas plausibly. "
        "COLOR & MATERIAL LOCK: preserve the EXACT original colors (hex-faithful "
        "brand/booth palette, no recoloring, no hue shift, no saturation change), "
        "surface materials (wood grain, matte/glossy panels, metal trusses, LED "
        "strips, fabric, glass), wall shapes, floor pattern, and lighting "
        "direction, intensity and temperature. DO NOT redesign, restyle, or "
        "redecorate anything. "
        "STRICTLY LOCK the exact original camera angle, perspective, viewpoint, "
        "structural geometry, wall/floor/ceiling layout, materials, colors, and "
        "lighting — DO NOT rotate, reframe, or re-project the view in any way. "
        f"{style_line}"
        "Output a clean, empty booth in the IDENTICAL viewpoint as the input. "
        "Photorealistic, no text, no watermark. "
        "Negative: furniture, people, logos, text, recolored surfaces, changed "
        "materials, changed lighting, changed camera angle, reframed composition, "
        "new walls, new openings, collage."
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

    `layout="multi"`: dua part gambar (@Image1 referensi asli = otoritas
    warna/material/arsitektur, @Image2 struktur bersih Tahap 1).
    `layout="dual_panel"`: satu gambar panel ganda (LEFT referensi asli,
    RIGHT struktur bersih); model wajib output SATU elevasi depan saja.
    """
    style_line = _style_line(
        caption=caption,
        category_slug=category_slug,
        primary_style_slug=primary_style_slug,
        prompt_blueprint=prompt_blueprint,
        lighting_profile=lighting_profile,
    )
    spatial = BOOTH_TYPE_SPATIAL.get(
        (booth_type or "").strip().lower(),
        BOOTH_TYPE_SPATIAL["inline"],
    )
    if layout == "dual_panel":
        intro = (
            "The attached image contains TWO side-by-side panels. LEFT panel = "
            "ORIGINAL REFERENCE booth (absolute authority for colors, materials, "
            "lighting, header/fascia silhouette, architectural motifs). RIGHT panel = "
            "the SAME booth already emptied (clean structure to re-project). "
            "Re-project the RIGHT panel into a straight-on, eye-level, centered "
            "front elevation view ONLY (orthographic straight-on front elevation, "
            "flat horizontal floor baseline, vertical walls parallel to frame "
            "edges). Output ONLY the single front elevation — never the two panels. "
        )
        negative_extra = "diptych, two panels, side-by-side layout, "
    else:
        intro = (
            "You receive TWO reference images. @Image1 = ORIGINAL REFERENCE booth "
            "(absolute authority for colors, materials, lighting, header/fascia "
            "silhouette, architectural motifs). @Image2 = the SAME booth already "
            "emptied (clean structure to re-project). "
            "Re-project @Image2 into a straight-on, eye-level, centered front "
            "elevation view ONLY (orthographic straight-on front elevation, flat "
            "horizontal floor baseline, vertical walls parallel to frame edges). "
        )
        negative_extra = ""
    return (
        f"{intro}"
        "Anchor EVERY color zone, material finish, header/fascia silhouette, and "
        "architectural motif to the ORIGINAL REFERENCE — match its exact palette "
        "and finishes, do not invent new ones. "
        f"{style_line}"
        f"Project specifications: {int(booth_width_cm)}cm wide x {int(booth_length_cm)}cm "
        f"deep x {int(booth_height_cm)}cm high. {spatial}. "
        "Proportions balanced to those dimensions. Photorealistic architectural "
        "visualization, clean background, no text, no watermark. "
        "Negative: interior items, furniture, logos, text, people, wrong colors, "
        "redesigned fascia, missing architectural motif from the original "
        f"reference, {negative_extra}isometric view, perspective angle, side view, "
        "collage."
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
) -> httpx.Response:
    """POST multipart /images/edits; part `image` diulang per gambar referensi.

    Konvensi OpenAI-compatible multi-image: `[("image", png1), ("image", png2)]`.
    Urutan part = urutan @Image1/@Image2 di prompt.
    """
    files = [("image", (name, data, "image/png")) for name, data in images]
    return await client.post(
        f"{base_url}/images/edits",
        headers={"Authorization": f"Bearer {api_key}"},
        data={"model": model, "prompt": prompt},
        files=files,
    )


async def _post_generations(
    *,
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
    model: str,
    prompt: str,
) -> httpx.Response:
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
) -> tuple[bytes, str, bool]:
    """Jalankan SATU tahap edits (multipart) + fallback generations + ekstrak bytes.

    `dual_panel_retry=(ref_png, pass1_png, panel_prompt)`: bila request
    multi-image ditolak instan (400/422), susun panel ganda dan coba ulang
    sekali sebagai single-image (tetap image-conditioned, BUKAN text-only).

    Mengembalikan (png_bytes_terverifikasi, kind, used_text_fallback).
    Semua kegagalan raise `MetaAIError` bertag `pass_no`.
    """
    label = f"Tahap {pass_no}"
    try:
        resp = await _post_edits(
            client=client, base_url=base_url, api_key=api_key,
            model=model, prompt=prompt, images=images,
        )
    except (httpx.TimeoutException, httpx.HTTPError) as exc:
        raise MetaAIError(
            f"/images/edits gagal ({exc.__class__.__name__})", pass_no=pass_no
        ) from exc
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
    logger.info(
        "Meta AI %s ok | project=%s | kind=%s | %d bytes | text_fallback=%s",
        label, project_id, kind, len(image_bytes), used_text_fallback,
    )
    return image_bytes, kind, used_text_fallback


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
) -> MetaImageResult:
    """Generate booth kosong 2 tahap via muse-image-1.0 lalu persist ke storage.

    Tahap 1: bersihkan isi DI TEMPAT (sudut asli); output TIDAK dipersist.
    Tahap 2: re-proyeksi output Tahap 1 ke elevasi depan + spek proyek;
    output final dipersist ke storage proyek.

    Raise `MetaAIError` (tanpa secret, bertag `pass_no`) untuk SEMUA
    kegagalan: auth, timeout, HTTP error, payload korup. Pemanggil
    (`apply-reference`) wajib fallback non-destruktif — tidak pernah 5xx
    ke user akibat provider.
    """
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
    prompt1 = build_pass1_cleanup_prompt(
        caption=caption,
        category_slug=category_slug,
        primary_style_slug=primary_style_slug,
        prompt_blueprint=prompt_blueprint,
        lighting_profile=lighting_profile,
    )
    style_kwargs = dict(
        caption=caption,
        category_slug=category_slug,
        primary_style_slug=primary_style_slug,
        prompt_blueprint=prompt_blueprint,
        lighting_profile=lighting_profile,
    )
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

    started = time.perf_counter()
    try:
        async with _client(pass_timeout, transport) as client:
            # --- Tahap 1: cleanup in-place (sudut asli dikunci). ---
            pass1_bytes, _, fb1 = await _run_single_pass(
                client=client, base_url=base_url, api_key=api_key,
                model=model, prompt=prompt1,
                images=[("reference.png", reference_png)],
                pass_no=1, project_id=project_id,
            )
            # --- Tahap 2: re-proyeksi dengan referensi ganda. ---
            try:
                pass1_png = normalize_reference_png(pass1_bytes)
            except MetaAIError as exc:
                exc.pass_no = 1
                raise
            image_bytes, kind, fb2 = await _run_single_pass(
                client=client, base_url=base_url, api_key=api_key,
                model=model, prompt=prompt2,
                images=[
                    ("image1_original_reference.png", reference_png),
                    ("image2_cleaned_structure.png", pass1_png),
                ],
                pass_no=2, project_id=project_id,
                dual_panel_retry=(reference_png, pass1_png, prompt2_panel),
            )
    except MetaAIError:
        raise
    except Exception as exc:  # noqa: BLE001 - kontrak: selalu MetaAIError ke pemanggil
        raise MetaAIError(f"error tak terduga: {exc.__class__.__name__}") from exc

    try:
        width: int | None = None
        height: int | None = None
        with Image.open(io.BytesIO(image_bytes)) as img:
            img.load()
            width, height = img.size
    except Exception:  # noqa: BLE001 - dimensi hanya metadata; magic sudah lolos
        width, height = None, None

    storage = get_storage()
    key = f"projects/{project_id}/base_canvas/{uuid.uuid4().hex}.png"
    image_url = await storage.save(key, image_bytes, "image/png")

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    used_text_fallback = bool(fb1 or fb2)
    logger.info(
        "Meta AI base canvas ok (2 tahap) | project=%s | model=%s | kind=%s | %dms | %dx%s | text_fallback=%s",
        project_id, model, kind, elapsed_ms, width or 0, height or 0, used_text_fallback,
    )
    return MetaImageResult(
        image_url=image_url,
        storage_key=key,
        raw_payload_kind=kind,
        width=width,
        height=height,
        render_time_ms=elapsed_ms,
        used_text_fallback=used_text_fallback,
    )
