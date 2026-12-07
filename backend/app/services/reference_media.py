import io
import hashlib
from pathlib import Path

from PIL import Image

from app.core.config import settings

# Placeholder for storage logic - assuming standard path access
MEDIA_ROOT = Path(settings.storage_local_root).resolve()
REFERENCES_DIR = MEDIA_ROOT / "references"


def _dhash(image: Image.Image, hash_size: int = 8) -> str:
    """Difference hash tanpa dependensi ekstra (fallback imagehash)."""
    gray = image.convert("L").resize(
        (hash_size + 1, hash_size), Image.Resampling.LANCZOS
    )
    pixels = list(gray.getdata())
    bits = 0
    for row in range(hash_size):
        for col in range(hash_size):
            left = pixels[row * (hash_size + 1) + col]
            right = pixels[row * (hash_size + 1) + col + 1]
            bits = (bits << 1) | int(left > right)
    return format(bits, f"0{hash_size * hash_size}b")

def calculate_phash(image_path: Path) -> str:
    with Image.open(image_path) as img:
        return _dhash(img)

def process_reference_image(file_data: bytes, original_filename: str) -> dict:
    """Validates, optimizes, and saves an image to local storage."""
    # 1. Validation
    try:
        img = Image.open(io.BytesIO(file_data))
    except Exception as e:
        raise ValueError(f"Invalid image file: {e}")

    if img.width < 640 or img.height < 400:
        raise ValueError("Resolution too low")
    
    aspect_ratio = img.width / img.height
    if aspect_ratio < 0.50 or aspect_ratio > 3.0:
        raise ValueError(
            f"Aspect ratio unsupported ({img.width}x{img.height}, "
            f"ar={aspect_ratio:.2f}; allowed 0.50–3.00)"
        )

    # 2. Paths
    file_hash = hashlib.sha256(file_data).hexdigest()
    full_path = REFERENCES_DIR / "full" / f"{file_hash}.webp"
    thumb_path = REFERENCES_DIR / "thumbs" / f"{file_hash}.webp"
    
    (REFERENCES_DIR / "full").mkdir(parents=True, exist_ok=True)
    (REFERENCES_DIR / "thumbs").mkdir(parents=True, exist_ok=True)

    # 3. Save optimized
    # Full
    full_img = img.copy()
    if full_img.width > 1600:
        full_img.thumbnail((1600, 1600))
    full_img.save(full_path, "WEBP", quality=85)
    
    # Thumb
    thumb_img = img.copy()
    thumb_img.thumbnail((480, 480))
    thumb_img.save(thumb_path, "WEBP", quality=80)
    
    return {
        "phash": _dhash(img),
        "local_image_url": f"/media/references/full/{file_hash}.webp",
        "thumbnail_url": f"/media/references/thumbs/{file_hash}.webp",
        "width": img.width,
        "height": img.height
    }
