"""Provider adapter AI Render (Muse Image / Mock).

Abstraksi `AIProvider` (ABC) dipisahkan dari sintaks provider:
  * `MetaImageRenderAdapter` — Muse Image `/images/edits` (produksi).
  * `MockRenderAdapter`      — PNG valid & deterministik lewat Pillow, tanpa
                              jaringan; HANYA bila `AI_RENDER_FORCE_MOCK=true`.
  * `UnconfiguredRenderAdapter` — gagal-cepat eksplisit bila kunci render
                                  belum dikonfigurasi (bukan mock diam-diam).

Aturan: kegagalan provider TIDAK PERNAH fallback diam-diam ke mock di
produksi — job ditandai `failed` dengan alasan eksplisit. Kredensial
Replicate warisan (`GPU_RENDER_*` / `AI_RENDER_*`) sengaja diabaikan.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import io
import ipaddress
import logging
import os
import socket
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx
from PIL import Image, ImageDraw, ImageEnhance

from app.core.config import settings
from app.storage import get_storage

logger = logging.getLogger("booth.ai_render")

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class RenderProviderError(RuntimeError):
    """Kegagalan provider eksternal, dengan konteks aman untuk logging (tanpa secret)."""

    def __init__(self, provider: str, detail: str, *, status_code: int | None = None) -> None:
        super().__init__(f"{provider}: {detail}")
        self.provider = provider
        self.detail = detail
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class RenderResult:
    """Hasil render yang siap disimpan ke RenderJob."""

    output_png_url: str
    render_time_ms: int
    mode: str            # mock | muse_image
    provider: str        # mock | muse_image
    fallback_reason: str | None = None


class AIProvider(ABC):
    """Kontrak provider render. `RenderAdapter` dipertahankan sebagai alias."""

    provider_name: str = "ai-provider"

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
    ) -> RenderResult:
        """Kembalikan RenderResult (URL output, durasi ms, mode, provider, fallback_reason)."""


# Kompatibilitas: kode lama memakai nama `RenderAdapter`.
RenderAdapter = AIProvider


def _redact(text: str | None, secret: str | None) -> str:
    if not text:
        return ""
    if not secret:
        return text[:500]
    return text.replace(secret, "***")[:500]


def _resolve_public_target(url: str) -> bool:
    """Validasi target URL: skema http(s), hostname ada, dan semua IP publik.

    SINKRON dan sengaja dipanggil di dalam thread terpisah (lihat `_is_allowed_target`),
    sehingga tidak pernah memakai event loop / asyncio.run di dalam async context.
    """
    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    try:
        infos = socket.getaddrinfo(
            parsed.hostname,
            port or (443 if parsed.scheme == "https" else 80),
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror:
        return False
    for info in infos:
        raw_ip = str(info[4][0]).split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(raw_ip)
        except ValueError:
            return False
        if (
            ip.is_loopback
            or ip.is_private
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_unspecified
            or ip.is_reserved
        ):
            return False
    return True


async def _is_allowed_target(url: str) -> bool:
    """SSRF ketat untuk URL terisi: tolak loopback/private/link-local/multicast.

    Bisa dikecualikan hanya untuk development lokal via BOOTH_ALLOW_PRIVATE_URLS=true.
    DNS dipakai di thread terpisah (`asyncio.to_thread`), aman dipanggil di dalam
    event loop aktif tanpa `asyncio.run`.
    """
    if os.getenv("BOOTH_ALLOW_PRIVATE_URLS", "").strip().lower() in {"1", "true", "yes", "on"}:
        return True
    try:
        return bool(await asyncio.to_thread(_resolve_public_target, url))
    except Exception:  # pragma: no cover - jaringan/DNS tidak tersedia
        return False


def _validate_png(payload: bytes, provider: str = "mock") -> None:
    if not payload.startswith(_PNG_MAGIC):
        raise RenderProviderError(provider, "composite bukan file PNG valid (header PNG tidak ditemukan)")


def _safe_host(url: str) -> str:
    try:
        return urlparse(url).hostname or "<invalid>"
    except ValueError:
        return "<invalid>"


class MockRenderAdapter(AIProvider):
    """Fallback cepat & deterministik (Pillow). Tanpa jaringan dan tanpa GPU."""

    provider_name = "mock"

    def __init__(self, forced_reason: str | None = None) -> None:
        self.forced_reason = forced_reason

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
    ) -> RenderResult:
        started = time.perf_counter()
        _validate_png(composite_bytes)
        logger.debug(
            "mock render | job=%s | preset=%s | strictness=%.2f | composite=%dB",
            job_id,
            lighting_preset,
            strictness_level,
            len(composite_bytes),
        )

        img = Image.open(io.BytesIO(composite_bytes)).convert("RGBA")

        if lighting_preset == "expo_bright":
            img = ImageEnhance.Contrast(img).enhance(1.15)
            img = ImageEnhance.Brightness(img).enhance(1.05)
        elif lighting_preset == "warm_gallery":
            overlay = Image.new("RGBA", img.size, (251, 191, 36, 35))
            img = Image.alpha_composite(img, overlay)
            img = ImageEnhance.Contrast(img).enhance(1.08)
        elif lighting_preset == "tech_neon":
            overlay = Image.new("RGBA", img.size, (56, 189, 248, 40))
            img = Image.alpha_composite(img, overlay)
            img = ImageEnhance.Contrast(img).enhance(1.25)
        elif lighting_preset == "daylight_atrium":
            img = ImageEnhance.Brightness(img).enhance(1.12)
            img = ImageEnhance.Color(img).enhance(1.08)

        draw = ImageDraw.Draw(img)
        w, h = img.size
        watermark = (
            f"BOOTH AI STUDIO · {lighting_preset.upper()} · "
            f"STRICTNESS {strictness_level:.2f} [MOCK · {job_id[:8]}]"
        )
        draw.rectangle([max(0, w - 420), h - 28, w - 8, h - 8], fill=(15, 23, 42, 200))
        draw.text((max(8, w - 412), h - 24), watermark[:120], fill=(248, 250, 252, 220))

        out_buf = io.BytesIO()
        img.save(out_buf, format="PNG", optimize=True)

        storage = get_storage()
        output_url = await storage.save(f"renders/{job_id}/final_render.png", out_buf.getvalue(), "image/png")

        elapsed_ms = int((time.perf_counter() - started) * 1000) + 250
        if self.forced_reason:
            logger.info("mock render dipaksa (forced) | job=%s | reason=%s", job_id, self.forced_reason)
        return RenderResult(
            output_png_url=output_url,
            render_time_ms=elapsed_ms,
            mode="mock",
            provider="mock",
            fallback_reason=self.forced_reason,
        )


# --------------------------------------------------------------------------- #
# Muse Image render adapter (provider render produksi)
# --------------------------------------------------------------------------- #

_META_EDITS_PATH = "/images/edits"
_META_OUTPUT_FORMAT = "png"
_META_EDITS_SIZE = "1792x1024"
# Retry TEPAT SEKALI (backoff detik) hanya untuk kegagalan transien.
_RENDER_RETRY_BACKOFF_SECONDS = 2.0
_RENDER_MAX_ATTEMPTS = 2
_TRANSIENT_RENDER_STATUSES = frozenset({429, 500, 502, 503, 504})

# Kunci booth pameran (natural-language negatives, warisan 53df336):
# render final tidak boleh berubah menjadi rumah/fasad permanen.
_BOOTH_LOCK_NEGATIVES = (
    "Do not turn this into a house, residential facade, apartment interior, "
    "or permanent retail room. Keep an open trade-show exhibition booth "
    "context. Do not add watermarks, logos, or distorted text."
)

_LIGHTING_INSTRUCTIONS = {
    "expo_bright": "Bright neutral expo hall lighting (around 5500K studio feel).",
    "warm_gallery": "Warm gallery tungsten ambience (around 3200K).",
    "tech_neon": "Cyber blue and magenta neon accent lighting.",
    "daylight_atrium": "Soft natural daylight rays as in an atrium.",
}


def _strictness_fidelity_block(strictness_level: float) -> str:
    """Terjemahkan slider 0-1 menjadi instruksi fidelitas edit graduated."""
    try:
        level = float(strictness_level)
    except (TypeError, ValueError):
        level = 0.85
    level = max(0.0, min(1.0, level))
    if level >= 0.75:
        return (
            "Strictly preserve the exact placement, scale, silhouette, and "
            "identity of every placed furniture and asset item and the booth "
            "geometry; only upgrade photorealistic lighting, shadows, "
            "reflections, and material realism."
        )
    if level >= 0.4:
        return (
            "Preserve the booth layout and the position and identity of every "
            "placed item, while refining shapes, finishes, lighting, and "
            "shadows for photorealism."
        )
    return (
        "Keep the overall booth layout recognizable, but feel free to "
        "creatively refine furniture shapes, finishes, lighting, and mood "
        "for a striking photorealistic render."
    )


def build_render_edit_prompt(
    *,
    prompt_raw: str,
    prompt_enhanced: str | None,
    lighting_preset: str,
    strictness_level: float,
) -> str:
    """Susun prompt edit Muse Image dari konteks studio (pure, unit-testable)."""
    base = (prompt_enhanced or prompt_raw or "").strip() or "Photorealistic exhibition booth render"
    lighting = _LIGHTING_INSTRUCTIONS.get(
        (lighting_preset or "").strip().lower(),
        "Neutral exhibition hall lighting.",
    )
    parts = [
        "Photorealistic final render of this exhibition booth, edited from the attached canvas image.",
        f"Design direction: {base}",
        f"Lighting: {lighting}",
        _strictness_fidelity_block(strictness_level),
        _BOOTH_LOCK_NEGATIVES,
    ]
    return " ".join(parts)


class MetaImageRenderAdapter(AIProvider):
    """Render final via Muse Image `/images/edits` (img2img terverifikasi).

    Kontrak identik dengan klien Base Generate (`meta_ai_image.py`):
    multipart `image` = Canvas Composite PNG, `output_format=png`,
    respons `b64_json` (atau unduh bila `url`), lalu persist lokal.
    Tepat 1x retry untuk transien; selain itu hard-fail eksplisit —
    TIDAK PERNAH fallback diam-diam ke mock.
    """

    provider_name = "muse_image"

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=httpx.Timeout(connect=10.0, read=300.0, write=60.0, pool=10.0),
            transport=self._transport,
        )

    async def _download(self, client: httpx.AsyncClient, url: str) -> bytes:
        try:
            res = await client.get(url)
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise RenderProviderError(
                self.provider_name, f"unduh output gagal ({exc.__class__.__name__})"
            ) from exc
        if res.status_code != 200 or not res.content.startswith(_PNG_MAGIC):
            raise RenderProviderError(
                self.provider_name,
                f"unduh output gagal (HTTP {res.status_code}, bukan PNG)",
                status_code=res.status_code,
            )
        return res.content

    def _is_transient(self, exc: BaseException, status: int | None) -> bool:
        if isinstance(exc, httpx.TimeoutException):
            return True
        if isinstance(exc, httpx.HTTPError):
            return True
        return status is not None and status in _TRANSIENT_RENDER_STATUSES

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
    ) -> RenderResult:
        _validate_png(composite_bytes, self.provider_name)
        prompt = build_render_edit_prompt(
            prompt_raw=prompt_raw,
            prompt_enhanced=prompt_enhanced,
            lighting_preset=lighting_preset,
            strictness_level=strictness_level,
        )
        started = time.perf_counter()
        last_error: RenderProviderError | None = None
        for attempt in range(1, _RENDER_MAX_ATTEMPTS + 1):
            try:
                image_bytes = await self._edit_once(
                    composite_bytes=composite_bytes, prompt=prompt, job_id=job_id,
                )
            except RenderProviderError as exc:
                last_error = exc
                transient = exc.status_code in _TRANSIENT_RENDER_STATUSES or (
                    exc.status_code is None and "jaringan" in exc.detail.lower()
                ) or "timeout" in exc.detail.lower()
                network = isinstance(exc.__cause__, (httpx.TimeoutException, httpx.HTTPError))
                if (transient or network) and attempt < _RENDER_MAX_ATTEMPTS:
                    logger.warning(
                        "Render Muse gagal transien (%s) — retry %d/%d dalam %.0fs | job=%s",
                        exc.detail[:160], attempt + 1, _RENDER_MAX_ATTEMPTS,
                        _RENDER_RETRY_BACKOFF_SECONDS, job_id,
                    )
                    await asyncio.sleep(_RENDER_RETRY_BACKOFF_SECONDS)
                    continue
                logger.error(
                    "Render Muse gagal | job=%s | status=%s | detail=%s",
                    job_id, exc.status_code, exc.detail,
                )
                raise
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            storage = get_storage()
            output_url = await storage.save(
                f"renders/{job_id}/final_render.png", image_bytes, "image/png"
            )
            logger.info(
                "Render Muse berhasil | job=%s | model=%s | %dms | %d bytes",
                job_id, self.model, elapsed_ms, len(image_bytes),
            )
            return RenderResult(
                output_png_url=output_url,
                render_time_ms=elapsed_ms,
                mode="muse_image",
                provider="muse_image",
            )
        assert last_error is not None  # pragma: no cover - loop selalu return/raise
        raise last_error

    async def _edit_once(
        self, *, composite_bytes: bytes, prompt: str, job_id: str
    ) -> bytes:
        try:
            async with self._client() as client:
                resp = await client.post(
                    f"{self.base_url}{_META_EDITS_PATH}",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    data={
                        "model": self.model,
                        "prompt": prompt,
                        "output_format": _META_OUTPUT_FORMAT,
                        "size": _META_EDITS_SIZE,
                    },
                    files=[("image", ("composite.png", composite_bytes, "image/png"))],
                )
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise RenderProviderError(
                self.provider_name, f"jaringan: {exc.__class__.__name__}"
            ) from exc
        if resp.status_code != 200:
            raise RenderProviderError(
                self.provider_name,
                f"HTTP {resp.status_code}: {_redact(resp.text, self.api_key)}",
                status_code=resp.status_code,
            )
        try:
            body = resp.json()
        except ValueError as exc:
            raise RenderProviderError(self.provider_name, "respons bukan JSON") from exc
        data = body.get("data") or []
        item = data[0] if isinstance(data, list) and data else {}
        if not isinstance(item, dict):
            raise RenderProviderError(self.provider_name, "respons tanpa item data")
        b64 = item.get("b64_json")
        if isinstance(b64, str) and b64.strip():
            try:
                raw = base64.b64decode(b64)
            except (ValueError, binascii.Error) as exc:
                raise RenderProviderError(
                    self.provider_name, "b64_json tidak valid"
                ) from exc
            if not raw.startswith(_PNG_MAGIC):
                raise RenderProviderError(
                    self.provider_name, "output bukan PNG valid"
                )
            return raw
        url = item.get("url")
        if isinstance(url, str) and url.strip():
            async with self._client() as client:
                return await self._download(client, url.strip())
        raise RenderProviderError(
            self.provider_name, "respons tidak memuat b64_json/url"
        )


class UnconfiguredRenderAdapter(AIProvider):
    """Adapter gagal-cepat bila kunci render belum dikonfigurasi (bukan mock)."""

    provider_name = "unconfigured"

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
    ) -> RenderResult:
        raise RenderProviderError(
            self.provider_name,
            "MODEL_API_KEY belum dikonfigurasi — render Muse Image tidak tersedia",
        )


def get_render_status() -> dict[str, Any]:
    """Status provider render aktif (aman untuk frontend; tanpa secret)."""
    if getattr(settings, "ai_render_force_mock", False):
        return {"provider": "mock", "model": "mock", "live": False}
    base_url = (getattr(settings, "meta_ai_base_url", "") or "").strip()
    api_key = (getattr(settings, "model_api_key", "") or "").strip()
    model = (
        (getattr(settings, "meta_ai_render_model", "") or "").strip()
        or (getattr(settings, "meta_ai_image_model", "") or "").strip()
        or "muse-image-1.0"
    )
    if base_url and api_key:
        return {"provider": "muse_image", "model": model, "live": True}
    return {"provider": "unconfigured", "model": model, "live": False}


def get_render_adapter() -> AIProvider:
    """Pilih provider render. Logging tanpa membocorkan kunci.

    `GPU_RENDER_*` / `AI_RENDER_*` warisan Replicate SENGAJA diabaikan agar
    kredensial mati tidak bisa membajak routing render.
    """
    if getattr(settings, "ai_render_force_mock", False):
        logger.info("Provider render: mock dipaksa (AI_RENDER_FORCE_MOCK=true)")
        return MockRenderAdapter(forced_reason="forced_mock")

    base_url = (getattr(settings, "meta_ai_base_url", "") or "").strip()
    api_key = (getattr(settings, "model_api_key", "") or "").strip()
    model = (
        (getattr(settings, "meta_ai_render_model", "") or "").strip()
        or (getattr(settings, "meta_ai_image_model", "") or "").strip()
        or "muse-image-1.0"
    )
    if base_url and api_key:
        logger.info("Provider render: muse_image (%s, model=%s)", _safe_host(base_url), model)
        return MetaImageRenderAdapter(base_url, api_key, model)
    logger.warning("Provider render: tidak terkonfigurasi (MODEL_API_KEY kosong)")
    return UnconfiguredRenderAdapter()
