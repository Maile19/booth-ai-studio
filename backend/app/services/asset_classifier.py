"""AI auto-categoriser untuk aset yang diunggah pengguna.

Logika wajib:
  1. Muat kategori aktif dari `asset_categories` DI DB (tidak ada hardcode).
  2. Coba Vision gateway (json strict) untuk klasifikasi bila dikonfigurasi.
  3. Validasi `category_slug` vs kategori hidup + `placement_zone` vs daftar tetap.
  4. Zero-failure fallback: keyword matching against `asset_categories.keywords`
     menggunakan nama/filename, lalu fallback ke kategori default (sort_order)
     tanpa gagal upload.
  5. Bila Vision gagal/timeout/JSON tidak valid, turun ke fallback (tidak raise).
"""
from __future__ import annotations

import base64
import io
import json
import logging
from typing import Any

from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import AssetCategory
from app.services.vision_gateway import post_chat_completion, resolve_vision_config

logger = logging.getLogger("booth.asset_classifier")

PLACEMENT_ZONES = ("floor", "wall", "ceiling", "tabletop", "structural", "flexible")

# Kategori emergensi bila DB kosong sama sekali (hanya pelindung terakhir).
_FALLBACK_SLUG = "furniture_seating"


class _CategoryCatalog:
    """Snapshot kategori aktif dari DB untuk satu sesi klasifikasi."""

    def __init__(self, rows: list[AssetCategory]) -> None:
        self.rows = rows
        self.by_slug = {r.slug: r for r in rows}

    @property
    def default(self) -> AssetCategory | None:
        return self.rows[0] if self.rows else None

    def get(self, slug: str | None) -> AssetCategory | None:
        if not slug:
            return None
        return self.by_slug.get(slug)


async def _load_catalog(db: AsyncSession) -> _CategoryCatalog:
    result = await db.execute(
        select(AssetCategory).where(AssetCategory.is_active == True).order_by(AssetCategory.sort_order)
    )
    return _CategoryCatalog(list(result.scalars().all()))


def _image_to_data_uri(image_path_or_bytes: str | bytes | io.BytesIO | Image.Image) -> str:
    """Ubah input gambar ke data URI PNG (bytes/path/BytesIO/PIL)."""
    if isinstance(image_path_or_bytes, Image.Image):
        img = image_path_or_bytes.convert("RGBA")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return f"data:image/png;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"

    if isinstance(image_path_or_bytes, (bytes, bytearray)):
        data = bytes(image_path_or_bytes)
    elif isinstance(image_path_or_bytes, str):
        with open(image_path_or_bytes, "rb") as fh:
            data = fh.read()
    elif isinstance(image_path_or_bytes, io.BytesIO):
        data = image_path_or_bytes.getvalue()
    else:
        # File-like lain (mis. UploadFile) — baca dari posisi sekarang.
        pos = getattr(image_path_or_bytes, "tell", lambda: 0)()
        try:
            if hasattr(image_path_or_bytes, "seek"):
                image_path_or_bytes.seek(0)
            data = image_path_or_bytes.read()  # type: ignore[union-attr]
        finally:
            if hasattr(image_path_or_bytes, "seek"):
                try:
                    image_path_or_bytes.seek(pos)
                except Exception:  # noqa: BLE001
                    pass
    if isinstance(data, str):
        data = data.encode("latin-1")
    return f"data:image/png;base64,{base64.b64encode(data).decode('ascii')}"


def _normalize_placement_zone(value: Any) -> str:
    zone = str(value or "").strip().lower()
    return zone if zone in PLACEMENT_ZONES else "floor"


def _clean_dimensions(width: Any, depth: Any, height: Any, cat: AssetCategory | None) -> dict[str, float]:
    def _num(v: Any, default: int) -> float:
        try:
            f = float(v)
        except (TypeError, ValueError):
            return float(default)
        if f <= 0:
            return float(default)
        return round(f, 1)

    return {
        "estimated_width_cm": _num(width, cat.default_width_cm if cat else 50),
        "estimated_depth_cm": _num(depth, cat.default_depth_cm if cat else 50),
        "estimated_height_cm": _num(height, cat.default_height_cm if cat else 80),
    }


def _build_vision_prompt(catalog: _CategoryCatalog) -> str:
    options = [
        {
            "slug": c.slug,
            "name_id": c.name_id,
            "placement_zone": c.placement_zone,
            "keywords": [k.strip() for k in (c.keywords or "").split(",") if k.strip()],
        }
        for c in catalog.rows
    ]
    return (
        "Klasifikasikan foto ini sebagai item aset yang akan dipasang di booth iklan.\n\n"
        f"Zona penempatan yang valid: {', '.join(PLACEMENT_ZONES)}.\n\n"
        "Kategori aktif (wajib memilih salah satu `category_slug`): "
        f"{json.dumps(options, ensure_ascii=False)}\n\n"
        "Kembalikan SELURUH jawaban sebagai satu objek JSON ini (tanpa teks lain):\n"
        '{\n'
        '  "category_slug": "<slug dari daftar>",\n'
        '  "placement_zone": "<satu zona valid>",\n'
        '  "suggested_name_id": "<nama produksi dalam Bahasa Indonesia>",\n'
        '  "estimated_width_cm": <angka>,\n'
        '  "estimated_depth_cm": <angka>,\n'
        '  "estimated_height_cm": <angka>,\n'
        '  "confidence": <0.0-1.0>\n'
        "}\n"
        "Jika ragu, pilih kategori yang paling mendekati dan turunkan confidence."
    )


def _extract_json(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    text = text.strip()
    if text.startswith("```"):
        parts = text.split("```")
        if len(parts) >= 2:
            text = parts[1]
            if text.startswith("json"):
                text = text[4:]
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


async def _vision_classify(catalog: _CategoryCatalog, data_uri: str) -> dict[str, Any] | None:
    """Klasifikasi Vision lewat gateway OpenAI-compatible.

    Konfigurasi resolve otomatis:
      1. ASSET_CLASSIFY_API_URL / ASSET_CLASSIFY_API_KEY (eksplisit).
      2. VISION_GATEWAY_URL / VISION_GATEWAY_API_KEY.
      3. Default 9Router lokal (127.0.0.1:8080, model "geminis").
    Bila fallback dimatikan dan tidak ada URL eksplisit → None (keyword only).
    """
    config = resolve_vision_config()
    if config is None:
        return None
    api_url, api_key, model, timeout = config

    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": _build_vision_prompt(catalog)},
                {"type": "image_url", "image_url": {"url": data_uri}},
            ],
        }
    ]
    raw = await post_chat_completion(
        api_url=api_url,
        api_key=api_key,
        model=model,
        messages=messages,
        max_tokens=400,
        timeout=timeout,
    )
    if not raw:
        return None
    return _extract_json(raw)


def _keyword_classify(
    catalog: _CategoryCatalog, hint: str, filename: str
) -> tuple[AssetCategory | None, str, float]:
    """Lightweight keyword matching; return (category, how, confidence)."""
    haystack = f"{hint or ''} {filename}".lower()
    best: AssetCategory | None = None
    best_score = 0
    best_reason = "none"

    for cat in catalog.rows:
        score = 0
        reason_parts: list[str] = []
        keywords = [k.strip() for k in (cat.keywords or "").split(",") if k.strip()]
        for kw in keywords:
            if kw and kw in haystack:
                score += 2
                reason_parts.append(f"kw:{kw}")
        if cat.slug and cat.slug in haystack:
            score += 3
            reason_parts.append(f"slug:{cat.slug}")
        name_id = (cat.name_id or "").lower()
        for token in name_id.replace("_", " ").replace("/", " ").split():
            if len(token) > 3 and token in haystack:
                score += 1
                reason_parts.append(f"name:{token}")
        if score > best_score:
            best_score = score
            best = cat
            best_reason = ",".join(reason_parts) or "none"

    if best is None or best_score == 0:
        return catalog.default, "fallback_default", 0.0
    return best, best_reason, min(0.95, 0.35 + best_score * 0.12)


async def classify_uploaded_asset(
    image_path_or_bytes: str | bytes | io.BytesIO | Image.Image,
    filename: str,
    user_hint_name: str | None,
    db: AsyncSession,
) -> dict[str, Any]:
    """Klasifikasi aset unggahan.

    Selalu mengembalikan dict konsisten (tidak raise untuk kegagalan Vision),
    dengan `source` menunjukkan asal klasifikasi (`vision`/`keywords`/...).
    """
    catalog = await _load_catalog(db)
    data_uri = _image_to_data_uri(image_path_or_bytes)

    # 1) Vision — never raise; any unexpected failure/timeout falls back to keywords.
    try:
        vision = await _vision_classify(catalog, data_uri)
    except Exception:  # noqa: BLE001 - classifier harus selalu return hasil
        logger.exception("asset vision error tak terduga di classify_uploaded_asset — turun ke keyword")
        vision = None
    if vision:
        cat = catalog.get(vision.get("category_slug"))
        if cat is not None:
            zone = _normalize_placement_zone(vision.get("placement_zone"))
            dims = _clean_dimensions(
                vision.get("estimated_width_cm"),
                vision.get("estimated_depth_cm"),
                vision.get("estimated_height_cm"),
                cat,
            )
            try:
                confidence = max(0.0, min(1.0, float(vision.get("confidence", 0.8))))
            except (TypeError, ValueError):
                confidence = 0.8
            return {
                "category_slug": cat.slug,
                "placement_zone": zone,
                "suggested_name_id": str(
                    vision.get("suggested_name_id") or user_hint_name or _stem(filename)
                ),
                **dims,
                "confidence": round(confidence, 2),
                "source": "vision",
            }

    # 2) Keyword matching
    cat, how, confidence = _keyword_classify(catalog, user_hint_name or "", filename)
    if cat is not None:
        dims = _clean_dimensions(None, None, None, cat)
        return {
            "category_slug": cat.slug,
            "placement_zone": cat.placement_zone,
            "suggested_name_id": user_hint_name or _stem(filename),
            **dims,
            "confidence": round(confidence, 2),
            "source": "keywords" if how != "fallback_default" else "fallback_default",
        }

    # 3) Fallback terakhir (bila DB kosong)
    return {
        "category_slug": _FALLBACK_SLUG,
        "placement_zone": "floor",
        "suggested_name_id": user_hint_name or _stem(filename),
        "estimated_width_cm": 50.0,
        "estimated_depth_cm": 50.0,
        "estimated_height_cm": 80.0,
        "confidence": 0.0,
        "source": "fallback_hardcoded",
    }


def _stem(filename: str | None) -> str:
    if not filename:
        return "Item Baru"
    return filename.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip() or "Item Baru"