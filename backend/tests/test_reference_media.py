"""Validasi media referensi: resolusi minimum + rentang aspek yang didukung.

Rentang aspek [0.50, 3.0] menerima foto portrait ponsel 9:16 (ar 0.5625,
kasus forensik 941x1672) hingga wide 3:1, sambil tetap menolak strip
ekstrem dan panorama ultra-lebar. Pesan error selalu memuat dimensi eksak
agar kegagalan panen/upload tidak lagi buta-debugging.
"""
from __future__ import annotations

import io

import pytest
from PIL import Image

from app.services.reference_media import process_reference_image


def _image_bytes(width: int, height: int) -> bytes:
    image = Image.new("RGB", (width, height), (90, 140, 200))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.mark.parametrize(
    "width, height",
    [
        (900, 1600),    # 9:16 portrait ponsel (kasus insiden)
        (941, 1672),    # 9:16 eksak dari URL panen yang ditolak
        (800, 1600),    # 1:2 batas bawah inklusif
        (800, 1200),    # 2:3 portrait
        (1000, 1000),   # 1:1 square
        (1200, 900),    # 4:3 landscape
        (1600, 900),    # 16:9 landscape
        (1800, 600),    # 3:1 batas atas inklusif
    ],
)
def test_supported_aspect_ratios_pass(width, height, tmp_path, monkeypatch):
    from app.services import reference_media

    monkeypatch.setattr(reference_media, "REFERENCES_DIR", tmp_path / "references")
    meta = process_reference_image(_image_bytes(width, height), "booth.png")
    assert meta["width"] == width
    assert meta["height"] == height
    assert meta["local_image_url"].endswith(".webp")


@pytest.mark.parametrize(
    "width, height",
    [
        (640, 1310),    # ar 0.49: di bawah lantai 0.50
        (700, 2800),    # ar 0.25: strip vertikal ekstrem
        (1810, 600),    # ar 3.02: di atas batas 3.0
        (3200, 900),    # panorama ultra-lebar
    ],
)
def test_unsupported_aspect_ratios_reject_with_dimensions(width, height):
    with pytest.raises(ValueError) as excinfo:
        process_reference_image(_image_bytes(width, height), "booth.png")
    message = str(excinfo.value)
    assert "Aspect ratio unsupported" in message
    assert f"{width}x{height}" in message
    assert f"ar={width / height:.2f}" in message
    assert "0.50" in message and "3.00" in message


def test_tiny_resolution_rejected_before_aspect_check():
    with pytest.raises(ValueError, match="Resolution too low"):
        process_reference_image(_image_bytes(639, 800), "kecil.png")
    with pytest.raises(ValueError, match="Resolution too low"):
        process_reference_image(_image_bytes(800, 399), "pendek.png")


def test_invalid_bytes_rejected():
    with pytest.raises(ValueError, match="Invalid image file"):
        process_reference_image(b"bukan gambar", "rusak.png")
