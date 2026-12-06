"""Kontrak input/output aset item pengguna (foto barang + dimensi fisik wajib)."""
from __future__ import annotations

import io
from datetime import datetime
from typing import Literal

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict

AssetCategory = Literal["chair", "table", "backdrop", "display", "led", "other"]

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_NOBG_UPLOAD_BYTES = 12 * 1024 * 1024

# Batas atas harga: menjaga kolom INTEGER tetap dalam jangkauan 64-bit dan
# menolak nilai absurd sebelum menyentuh storage/DB (dulu 10^30 -> HTTP 500 + file orphan).
MAX_UNIT_PRICE = 10**12

# Tipe yang diterima, dipetakan ke ekstensi kanonik.
ALLOWED_CONTENT_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}

# Format Pillow -> (content_type kanonik, ekstensi).
_FORMAT_MAP = {
    "JPEG": ("image/jpeg", ".jpg"),
    "PNG": ("image/png", ".png"),
    "WEBP": ("image/webp", ".webp"),
}

# Cegah decompression bomb: 40 MP masih jauh di atas kebutuhan foto barang.
MAX_IMAGE_PIXELS = 40_000_000


class ImageValidationError(Exception):
    """Isi file bukan gambar valid yang didukung."""


def sniff_image(data: bytes) -> tuple[str, str, int, int]:
    """Deteksi tipe gambar dari ISI file, bukan dari header Content-Type kiriman klien.

    Mengembalikan (content_type, ekstensi, lebar, tinggi). Melempar ImageValidationError
    bila isi file bukan JPEG/PNG/WEBP yang valid.
    """
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            probe.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ImageValidationError("Isi file bukan gambar yang valid") from exc

    if not fmt or fmt.upper() not in _FORMAT_MAP:
        raise ImageValidationError(f"Format gambar tidak didukung: {fmt or 'unknown'}")

    # verify() mengosongkan objek -> buka ulang untuk membaca dimensi.
    try:
        with Image.open(io.BytesIO(data)) as again:
            width, height = again.size
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ImageValidationError("Gambar rusak / tidak dapat dibaca") from exc

    if width <= 0 or height <= 0:
        raise ImageValidationError("Dimensi piksel gambar tidak valid")

    content_type, ext = _FORMAT_MAP[fmt.upper()]
    return content_type, ext, width, height


class AssetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    category: str
    original_url: str
    nobg_png_url: str | None
    dim_length_cm: float
    dim_width_cm: float
    dim_height_cm: float
    estimated_unit_price: int
    created_at: datetime
    category_slug: str | None = None
    placement_zone: str | None = None
    auto_classified: bool = False


class AssetUploadResult(AssetRead):
    bg_removal_status: Literal["done", "skipped", "failed"]
    bg_removal_reason: str | None = None
    # Dimensi piksel hasil deteksi isi file (bukan dari klien) — dipakai kanvas
    # untuk menghitung rasio skala nyata.
    pixel_width: int | None = None
    pixel_height: int | None = None
