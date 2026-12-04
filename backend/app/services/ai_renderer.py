"""Abstraksi AI Render Adapter (Fal.ai / RunPod / Replicate / Mock).

Aturan [00]: bila GPU_RENDER_API_URL / GPU_RENDER_API_KEY belum diisi,
otomatis fallback ke MockRenderAdapter (Pillow ringan) dengan mode: "mock" tanpa error
dan tanpa menjalankan model AI lokal di VPS.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
import io
import time
from typing import Tuple

import httpx
from PIL import Image, ImageEnhance, ImageDraw, ImageFont

from app.core.config import settings
from app.storage import get_storage


class RenderAdapter(ABC):
    @abstractmethod
    async def render(
        self,
        composite_bytes: bytes,
        mask_bytes: bytes | None,
        layout_bytes: bytes | None,
        prompt_raw: str,
        prompt_enhanced: str | None,
        lighting_preset: str,
        strictness_level: float,
        job_id: str,
    ) -> Tuple[str, int, str]:
        """Kembalikan (output_png_url, render_time_ms, mode)."""


class MockRenderAdapter(RenderAdapter):
    async def render(
        self,
        composite_bytes: bytes,
        mask_bytes: bytes | None,
        layout_bytes: bytes | None,
        prompt_raw: str,
        prompt_enhanced: str | None,
        lighting_preset: str,
        strictness_level: float,
        job_id: str,
    ) -> Tuple[str, int, str]:
        t0 = time.perf_counter()

        # Decode composite image
        img = Image.open(io.BytesIO(composite_bytes)).convert("RGBA")
        
        # Apply lighting preset effects using Pillow
        if lighting_preset == "expo_bright":
            img = ImageEnhance.Contrast(img).enhance(1.15)
            img = ImageEnhance.Brightness(img).enhance(1.05)
        elif lighting_preset == "warm_gallery":
            # Add warm amber overlay
            overlay = Image.new("RGBA", img.size, (251, 191, 36, 35))
            img = Image.alpha_composite(img, overlay)
            img = ImageEnhance.Contrast(img).enhance(1.08)
        elif lighting_preset == "tech_neon":
            # Add cool cyan/neon overlay & contrast boost
            overlay = Image.new("RGBA", img.size, (56, 189, 248, 40))
            img = Image.alpha_composite(img, overlay)
            img = ImageEnhance.Contrast(img).enhance(1.25)
        elif lighting_preset == "daylight_atrium":
            img = ImageEnhance.Brightness(img).enhance(1.12)
            img = ImageEnhance.Color(img).enhance(1.08)

        # Draw subtle watermark / render info at bottom right
        draw = ImageDraw.Draw(img)
        watermark_text = f"BOOTH AI STUDIO · {lighting_preset.upper()} · STRICTNESS {strictness_level:.2f} [MOCK]"
        w, h = img.size
        # Draw dark translucent bar
        draw.rectangle([w - 380, h - 28, w - 8, h - 8], fill=(15, 23, 42, 200))
        draw.text((w - 372, h - 24), watermark_text, fill=(248, 250, 252, 220))

        # Save result to PNG bytes
        out_buf = io.BytesIO()
        img.save(out_buf, format="PNG", optimize=True)
        png_bytes = out_buf.getvalue()

        # Store in object storage backend (local or S3/R2)
        storage = get_storage()
        key = f"renders/{job_id}/final_render.png"
        output_url = await storage.save(key, png_bytes, "image/png")

        render_time_ms = int((time.perf_counter() - t0) * 1000) + 250  # simulate brief render time
        return output_url, render_time_ms, "mock"


class ExternalHTTPRenderAdapter(RenderAdapter):
    def __init__(self, api_url: str, api_key: str):
        self.api_url = api_url
        self.api_key = api_key
        self._fallback = MockRenderAdapter()

    async def render(
        self,
        composite_bytes: bytes,
        mask_bytes: bytes | None,
        layout_bytes: bytes | None,
        prompt_raw: str,
        prompt_enhanced: str | None,
        lighting_preset: str,
        strictness_level: float,
        job_id: str,
    ) -> Tuple[str, int, str]:
        if not self.api_url or not self.api_key:
            return await self._fallback.render(
                composite_bytes, mask_bytes, layout_bytes, prompt_raw,
                prompt_enhanced, lighting_preset, strictness_level, job_id
            )

        headers = {"Authorization": f"Bearer {self.api_key}"}
        files = {
            "composite": ("composite.png", composite_bytes, "image/png"),
        }
        if mask_bytes:
            files["mask"] = ("mask.png", mask_bytes, "image/png")

        data = {
            "prompt": prompt_enhanced or prompt_raw,
            "lighting_preset": lighting_preset,
            "strictness_level": str(strictness_level),
            "job_id": job_id,
        }

        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                res = await client.post(self.api_url, data=data, files=files, headers=headers)
                if res.status_code in {200, 201}:
                    body = res.json()
                    png_url = body.get("output_png_url")
                    if png_url:
                        render_time_ms = int((time.perf_counter() - t0) * 1000)
                        return png_url, render_time_ms, "live"
        except Exception:
            pass

        return await self._fallback.render(
            composite_bytes, mask_bytes, layout_bytes, prompt_raw,
            prompt_enhanced, lighting_preset, strictness_level, job_id
        )


def get_render_adapter() -> RenderAdapter:
    url = getattr(settings, "gpu_render_api_url", None)
    key = getattr(settings, "gpu_render_api_key", None)
    if url and key:
        return ExternalHTTPRenderAdapter(url, key)
    return MockRenderAdapter()
