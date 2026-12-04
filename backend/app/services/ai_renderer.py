"""Provider adapter AI Render (Replicate / endpoint HTTP kustom / Mock).

Abstraksi `AIProvider` (ABC) dipisahkan dari sintaks provider:
  * `MockRenderAdapter`          — PNG valid & deterministik lewat Pillow, tanpa jaringan.
  * `ExternalHTTPRenderAdapter`  — Replicate Predictions API (slug `owner/model:version`
                                  atau URL `/v1/models/{owner}/{name}/predictions`) atau
                                  endpoint HTTP kustom (multipart + JSON output).

Aturan [00]: bila `GPU_RENDER_API_URL` / `GPU_RENDER_API_KEY` kosong, otomatis memakai
MockRenderAdapter (aman di VPS tanpa GPU). Bila provider eksternal gagal, TIDAK disembunyikan:
error asli dilogs (`logger.error`/`logger.warning`) dan dilaporkan kembali melalui
`RenderResult.fallback_reason` + `provider="mock"`, supaya bisa didebug di produksi.
"""
from __future__ import annotations

import asyncio
import base64
import io
import ipaddress
import logging
import os
import re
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

_REPLICATE_API = "https://api.replicate.com/v1"
_SLUG_RE = re.compile(
    r"^(?P<owner>[A-Za-z0-9._-]+)/(?P<name>[A-Za-z0-9._-]+)"
    r"(?::(?P<version>[A-Za-z0-9._-]+))?$"
)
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
    mode: str            # mock | live | replicate
    provider: str        # mock | replicate | external-http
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


def _data_uri(composite_bytes: bytes) -> str:
    encoded = base64.b64encode(composite_bytes).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def _first_output(output: object) -> str | None:
    if isinstance(output, str) and output.strip():
        return output.strip()
    if isinstance(output, list) and output and isinstance(output[0], str):
        return output[0].strip()
    return None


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


def _validate_png(payload: bytes) -> None:
    if not payload.startswith(_PNG_MAGIC):
        raise RenderProviderError("mock", "composite bukan file PNG valid (header PNG tidak ditemukan)")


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


class _ReplicateTarget:
    __slots__ = ("kind", "owner", "name", "version")

    def __init__(self, kind: str, owner: str = "", name: str = "", version: str | None = None) -> None:
        self.kind = kind          # "model" (latest) | "prediction" (butuh version)
        self.owner = owner
        self.name = name
        self.version = version


def _parse_replicate_target(api_url: str) -> _ReplicateTarget | None:
    """Kembalikan target Replicate bila api_url merujuk Replicate, selain itu None."""
    value = api_url.strip()
    if value.startswith(("http://", "https://")):
        parsed = urlparse(value)
        if "replicate.com" not in (parsed.hostname or ""):
            return None
        parts = [p for p in parsed.path.split("/") if p]
        if "models" in parts and "predictions" in parts:
            idx = parts.index("models")
            if len(parts) >= idx + 3:
                return _ReplicateTarget("model", parts[idx + 1], parts[idx + 2], None)
        return _ReplicateTarget("prediction")
    match = _SLUG_RE.match(value)
    if not match:
        return None
    return _ReplicateTarget(
        "prediction" if match.group("version") else "model",
        match.group("owner"),
        match.group("name"),
        match.group("version"),
    )


class ExternalHTTPRenderAdapter(AIProvider):
    """Provider eksternal: Replicate Predictions API atau endpoint HTTP kustom."""

    provider_name = "external-http"

    def __init__(
        self,
        api_url: str,
        api_key: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        max_poll_seconds: float = 600.0,
        poll_interval: float = 2.0,
        input_fields: dict[str, str] | None = None,
    ) -> None:
        self.api_url = api_url.strip()
        self.api_key = api_key
        self._transport = transport
        self._max_poll_seconds = max_poll_seconds
        self._poll_interval = poll_interval
        self._input_fields = input_fields or {"prompt": "{prompt}", "image": "{image}"}
        self._fallback = MockRenderAdapter()

    @property
    def _target(self) -> _ReplicateTarget | None:
        return _parse_replicate_target(self.api_url)

    @property
    def active_provider(self) -> str:
        return "replicate" if self._target else "external-http"

    def _build_input(
        self,
        prompt_raw: str,
        prompt_enhanced: str | None,
        lighting_preset: str,
        strictness_level: float,
        composite_bytes: bytes,
        job_id: str,
    ) -> dict[str, Any]:
        prompt = (prompt_enhanced or prompt_raw or "").strip()
        variables = {
            "prompt": prompt,
            "image": _data_uri(composite_bytes),
            "lighting": lighting_preset,
            "strictness": str(strictness_level),
            "job_id": job_id,
        }
        input_data: dict[str, Any] = {}
        for key, template in self._input_fields.items():
            try:
                input_data[key] = template.format(**variables)
            except KeyError as exc:
                raise RenderProviderError(
                    self.active_provider,
                    f"template input field {key!r} merujuk placeholder tak dikenal: {exc}",
                ) from exc
        return input_data

    @staticmethod
    def _extract_output(body: dict[str, Any]) -> str | None:
        for key in ("output_png_url", "output_url", "url"):
            value = body.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return _first_output(body.get("output"))

    # ------------------------------------------------------------------- render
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
        if not self.api_url or not self.api_key:
            return await self._fallback_to_mock(
                job_id,
                "konfigurasi provider kosong (GPU_RENDER_API_URL / GPU_RENDER_API_KEY)",
                composite_bytes, mask_bytes, layout_bytes,
                prompt_raw, prompt_enhanced, lighting_preset, strictness_level,
            )

        _validate_png(composite_bytes)
        target = self._target
        started = time.perf_counter()

        if target is not None:
            return await self._render_replicate(
                target, composite_bytes, mask_bytes, layout_bytes,
                prompt_raw, prompt_enhanced, lighting_preset, strictness_level, job_id, started,
            )

        if not await _is_allowed_target(self.api_url):
            return await self._fallback_to_mock(
                job_id,
                f"target dilarang SSRF: {_safe_host(self.api_url)}",
                composite_bytes, mask_bytes, layout_bytes,
                prompt_raw, prompt_enhanced, lighting_preset, strictness_level,
            )

        return await self._render_generic_http(
            composite_bytes, mask_bytes, layout_bytes,
            prompt_raw, prompt_enhanced, lighting_preset, strictness_level, job_id, started,
        )

    async def _render_replicate(
        self,
        target: _ReplicateTarget,
        composite_bytes: bytes,
        mask_bytes: bytes | None,
        layout_bytes: bytes | None,
        prompt_raw: str,
        prompt_enhanced: str | None,
        lighting_preset: str,
        strictness_level: float,
        job_id: str,
        started: float,
    ) -> RenderResult:
        if not target.owner or not target.name:
            return await self._fallback_to_mock(
                job_id,
                "Replicate butuh model `owner/model` (atau URL /v1/models/owner/model/predictions)",
                composite_bytes, mask_bytes, layout_bytes,
                prompt_raw, prompt_enhanced, lighting_preset, strictness_level,
            )

        input_data = self._build_input(
            prompt_raw, prompt_enhanced, lighting_preset, strictness_level, composite_bytes, job_id
        )
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}

        if target.kind == "model":
            create_url = f"{_REPLICATE_API}/models/{target.owner}/{target.name}/predictions"
            payload: dict[str, Any] = {"input": input_data}
        else:
            if not target.version:
                return await self._fallback_to_mock(
                    job_id,
                    "Replicate butuh versi model (format: owner/model:version)",
                    composite_bytes, mask_bytes, layout_bytes,
                    prompt_raw, prompt_enhanced, lighting_preset, strictness_level,
                )
            create_url = f"{_REPLICATE_API}/predictions"
            payload = {"version": target.version, "input": input_data}

        prediction_id = ""
        try:
            async with self._client() as client:
                create_res = await client.post(create_url, headers=headers, json=payload)
                if create_res.status_code not in {201, 202}:
                    raise RenderProviderError(
                        "replicate",
                        f"create prediction HTTP {create_res.status_code}: "
                        f"{_redact(create_res.text, self.api_key)}",
                        status_code=create_res.status_code,
                    )
                prediction_id = create_res.json().get("id", "")
                if not prediction_id:
                    raise RenderProviderError("replicate", "respons tidak berisi `id` prediksi")
                output_url = await self._await_prediction(client, prediction_id, headers)
        except RenderProviderError as exc:
            logger.error(
                "Render Replicate gagal | job=%s | model=%s/%s | version=%s | status=%s | detail=%s",
                job_id, target.owner, target.name, target.version or "latest",
                exc.status_code, exc.detail,
            )
            return await self._fallback_to_mock(
                job_id, f"replicate: {exc.detail}",
                composite_bytes, mask_bytes, layout_bytes,
                prompt_raw, prompt_enhanced, lighting_preset, strictness_level,
            )
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            logger.error(
                "Render Replicate gagal (jaringan) | job=%s | model=%s/%s | error=%s",
                job_id, target.owner, target.name, exc.__class__.__name__,
            )
            return await self._fallback_to_mock(
                job_id, f"replicate: jaringan: {exc.__class__.__name__}",
                composite_bytes, mask_bytes, layout_bytes,
                prompt_raw, prompt_enhanced, lighting_preset, strictness_level,
            )
        except Exception as exc:  # noqa: BLE001 - fallback harus selalu dijanjikan
            logger.exception(
                "Render Replicate error tak terduga | job=%s | model=%s/%s", job_id, target.owner, target.name
            )
            return await self._fallback_to_mock(
                job_id, f"replicate: {exc.__class__.__name__}: {exc}",
                composite_bytes, mask_bytes, layout_bytes,
                prompt_raw, prompt_enhanced, lighting_preset, strictness_level,
            )

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        logger.info(
            "Render Replicate berhasil | job=%s | model=%s/%s | prediction=%s | %dms",
            job_id, target.owner, target.name, prediction_id, elapsed_ms,
        )
        return RenderResult(
            output_png_url=output_url,
            render_time_ms=elapsed_ms,
            mode="replicate",
            provider="replicate",
        )

    async def _await_prediction(
        self, client: httpx.AsyncClient, prediction_id: str, headers: dict[str, str]
    ) -> str:
        deadline = time.monotonic() + self._max_poll_seconds
        interval = self._poll_interval
        url = f"{_REPLICATE_API}/predictions/{prediction_id}"
        while True:
            await asyncio.sleep(interval)
            interval = min(interval * 1.5, 10.0)
            if time.monotonic() >= deadline:
                raise RenderProviderError("replicate", "timeout menunggu prediksi selesai")
            res = await client.get(url, headers=headers)
            if res.status_code != 200:
                raise RenderProviderError(
                    "replicate",
                    f"poll HTTP {res.status_code}: {_redact(res.text, self.api_key)}",
                    status_code=res.status_code,
                )
            body = res.json()
            status = body.get("status")
            if status == "succeeded":
                output_url = _first_output(body.get("output"))
                if not output_url:
                    raise RenderProviderError("replicate", "prediksi selesai tanpa output URL")
                return output_url
            if status in {"failed", "canceled"}:
                raise RenderProviderError(
                    "replicate",
                    f"prediksi {status}: {body.get('error') or body.get('logs') or 'tanpa detail'}",
                )
            # processing / starting / canceling: lanjut polling

    async def _render_generic_http(
        self,
        composite_bytes: bytes,
        mask_bytes: bytes | None,
        layout_bytes: bytes | None,
        prompt_raw: str,
        prompt_enhanced: str | None,
        lighting_preset: str,
        strictness_level: float,
        job_id: str,
        started: float,
    ) -> RenderResult:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        files: dict[str, Any] = {"composite": ("composite.png", composite_bytes, "image/png")}
        if mask_bytes:
            files["mask"] = ("mask.png", mask_bytes, "image/png")
        if layout_bytes:
            files["layout"] = ("layout.png", layout_bytes, "image/png")
        data = {
            "prompt": prompt_enhanced or prompt_raw,
            "lighting_preset": lighting_preset,
            "strictness_level": str(strictness_level),
            "job_id": job_id,
        }
        try:
            async with self._client() as client:
                res = await client.post(self.api_url, data=data, files=files, headers=headers)
                if res.status_code not in {200, 201}:
                    raise RenderProviderError(
                        self.active_provider,
                        f"HTTP {res.status_code}: {_redact(res.text, self.api_key)}",
                        status_code=res.status_code,
                    )
                try:
                    body = res.json()
                except ValueError as exc:
                    raise RenderProviderError(self.active_provider, "respons bukan JSON") from exc
                output_url = self._extract_output(body)
                if not output_url:
                    raise RenderProviderError(
                        self.active_provider, "respons tidak memuat output_png_url/output/url"
                    )
        except RenderProviderError as exc:
            logger.error(
                "Render HTTP gagal | job=%s | url=%s | status=%s | detail=%s",
                job_id, _safe_host(self.api_url), exc.status_code, exc.detail,
            )
            return await self._fallback_to_mock(
                job_id, f"{self.active_provider}: {exc.detail}",
                composite_bytes, mask_bytes, layout_bytes,
                prompt_raw, prompt_enhanced, lighting_preset, strictness_level,
            )
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            logger.error(
                "Render HTTP gagal (jaringan) | job=%s | url=%s | error=%s",
                job_id, _safe_host(self.api_url), exc.__class__.__name__,
            )
            return await self._fallback_to_mock(
                job_id, f"{self.active_provider}: jaringan: {exc.__class__.__name__}",
                composite_bytes, mask_bytes, layout_bytes,
                prompt_raw, prompt_enhanced, lighting_preset, strictness_level,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Render HTTP error tak terduga | job=%s", job_id)
            return await self._fallback_to_mock(
                job_id, f"{self.active_provider}: {exc.__class__.__name__}: {exc}",
                composite_bytes, mask_bytes, layout_bytes,
                prompt_raw, prompt_enhanced, lighting_preset, strictness_level,
            )

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        logger.info(
            "Render HTTP berhasil | job=%s | url=%s | %dms",
            job_id, _safe_host(self.api_url), elapsed_ms,
        )
        return RenderResult(
            output_png_url=output_url,
            render_time_ms=elapsed_ms,
            mode="live",
            provider=self.active_provider,
        )

    async def _fallback_to_mock(
        self,
        job_id: str,
        reason: str,
        composite_bytes: bytes,
        mask_bytes: bytes | None,
        layout_bytes: bytes | None,
        prompt_raw: str,
        prompt_enhanced: str | None,
        lighting_preset: str,
        strictness_level: float,
    ) -> RenderResult:
        safe_reason = _redact(reason, self.api_key)
        logger.warning(
            "Fallback ke MockRenderAdapter | provider=%s | job=%s | reason=%s",
            self.active_provider, job_id, safe_reason,
        )
        result = await self._fallback.render(
            composite_bytes, mask_bytes, layout_bytes,
            prompt_raw, prompt_enhanced, lighting_preset, strictness_level, job_id,
        )
        return RenderResult(
            output_png_url=result.output_png_url,
            render_time_ms=result.render_time_ms,
            mode="mock",
            provider="mock",
            fallback_reason=safe_reason,
        )

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=httpx.Timeout(connect=10.0, read=300.0, write=60.0, pool=10.0),
            transport=self._transport,
            follow_redirects=False,
        )


def get_render_adapter() -> AIProvider:
    """Pilih provider render. Logging tanpa membocorkan kunci."""
    if getattr(settings, "ai_render_force_mock", False):
        logger.info("Provider render: mock dipaksa (AI_RENDER_FORCE_MOCK=true)")
        return MockRenderAdapter(forced_reason="forced_mock")

    url = getattr(settings, "gpu_render_api_url", None)
    key = getattr(settings, "gpu_render_api_key", None)
    if url and key:
        logger.info("Provider render: %s", _safe_host(url))
        return ExternalHTTPRenderAdapter(url, key)
    logger.info("Provider render: mock (GPU_RENDER_API_URL / GPU_RENDER_API_KEY belum dikonfigurasi)")
    return MockRenderAdapter()