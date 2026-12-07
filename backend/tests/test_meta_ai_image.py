"""Provider Meta AI muse-image-1.0: config, normalisasi PNG, prompt, HTTP.

Semua HTTP dimock via `httpx.MockTransport` (tanpa jaringan). Storage memakai
root tmp sesi-test dari conftest (tidak menulis repo/produksi).
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
from pathlib import Path

import httpx
import pytest
from PIL import Image

from app.core.config import settings
from app.services import meta_ai_image
from app.services.meta_ai_image import (
    MetaAIError,
    build_empty_booth_prompt,
    generate_empty_booth,
    normalize_reference_png,
    resolve_meta_config,
)


def _png_bytes(color=(40, 90, 160), size=(900, 700)) -> bytes:
    image = Image.new("RGB", size, color)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _webp_bytes(color=(40, 90, 160), size=(900, 700)) -> bytes:
    image = Image.new("RGB", size, color)
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP")
    return buffer.getvalue()


# --------------------------------------------------------------------------- #
# Konfigurasi                                                                 #
# --------------------------------------------------------------------------- #


def test_resolve_meta_config_none_without_key(monkeypatch):
    monkeypatch.setattr(settings, "model_api_key", None)
    assert resolve_meta_config() is None
    monkeypatch.setattr(settings, "model_api_key", "   ")
    assert resolve_meta_config() is None


def test_resolve_meta_config_defaults(monkeypatch):
    monkeypatch.setattr(settings, "model_api_key", "test-key")
    monkeypatch.setattr(settings, "meta_ai_base_url", "https://api.meta.ai/v1")
    monkeypatch.setattr(settings, "meta_ai_image_model", "muse-image-1.0")
    monkeypatch.setattr(settings, "meta_ai_timeout_seconds", 150.0)
    base_url, api_key, model, timeout = resolve_meta_config()
    assert base_url == "https://api.meta.ai/v1"
    assert api_key == "test-key"
    assert model == "muse-image-1.0"
    assert timeout == 150.0


def test_resolve_meta_config_appends_v1(monkeypatch):
    monkeypatch.setattr(settings, "model_api_key", "k")
    monkeypatch.setattr(settings, "meta_ai_base_url", "https://api.meta.ai")
    base_url, _, _, _ = resolve_meta_config()
    assert base_url == "https://api.meta.ai/v1"


# --------------------------------------------------------------------------- #
# Normalisasi WebP -> PNG                                                     #
# --------------------------------------------------------------------------- #


def test_normalize_reference_png_converts_webp():
    out = normalize_reference_png(_webp_bytes())
    assert out.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(out)) as img:
        assert img.format == "PNG"
        assert img.size == (900, 700)


def test_normalize_reference_png_caps_longest_side():
    out = normalize_reference_png(_png_bytes(size=(3000, 100)), max_side=1536)
    with Image.open(io.BytesIO(out)) as img:
        assert max(img.size) <= 1536


def test_normalize_reference_png_rejects_garbage():
    with pytest.raises(MetaAIError):
        normalize_reference_png(b"bukan gambar sama sekali")


# --------------------------------------------------------------------------- #
# Prompt                                                                      #
# --------------------------------------------------------------------------- #


def test_build_empty_booth_prompt_injects_specs_and_style():
    prompt = build_empty_booth_prompt(
        booth_width_cm=300,
        booth_length_cm=600,
        booth_height_cm=250,
        booth_type="corner",
        caption="Tech booth",
        category_slug="tech_futuristic",
        primary_style_slug="tech_futuristic",
        prompt_blueprint="LED wall, glossy floor",
        lighting_profile="neon_futuristic",
    )
    lowered = prompt.lower()
    assert "300cm wide x 600cm deep x 250cm high" in prompt
    assert "corner booth type" in lowered
    assert "open on the front and one side" in lowered
    assert "tech_futuristic" in prompt
    assert "LED wall" in prompt
    assert "straight-on, eye-level" in lowered
    assert "remove 100% of interior items" in lowered
    assert "third-party logos" in lowered


@pytest.mark.parametrize(
    "booth_type, spatial",
    [
        ("inline", "open on the front side only"),
        ("corner", "open on the front and one side"),
        ("peninsula", "only the back side is walled"),
        ("island", "open on all four sides"),
        ("unknown-type", "open on the front side only"),  # fallback inline
    ],
)
def test_build_empty_booth_prompt_spatial_per_type(booth_type, spatial):
    prompt = build_empty_booth_prompt(
        booth_width_cm=300, booth_length_cm=300, booth_height_cm=250,
        booth_type=booth_type,
    )
    assert spatial in prompt.lower()


# --------------------------------------------------------------------------- #
# generate_empty_booth (MockTransport)                                        #
# --------------------------------------------------------------------------- #


def _run(coro):
    return asyncio.run(coro)


def _with_key(monkeypatch):
    monkeypatch.setattr(settings, "model_api_key", "test-key")
    monkeypatch.setattr(settings, "meta_ai_base_url", "https://api.meta.ai/v1")
    monkeypatch.setattr(settings, "meta_ai_image_model", "muse-image-1.0")
    monkeypatch.setattr(settings, "meta_ai_timeout_seconds", 30.0)


def test_generate_edits_b64_persists_to_storage(monkeypatch):
    _with_key(monkeypatch)
    payload = base64.b64encode(_png_bytes()).decode("ascii")
    seen: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.url.path == "/v1/images/edits"
        assert request.headers["authorization"] == "Bearer test-key"
        assert "multipart/form-data" in request.headers["content-type"]
        return httpx.Response(200, json={"data": [{"b64_json": payload}]})

    result = _run(
        generate_empty_booth(
            reference_bytes=_webp_bytes(),
            project_id="proj-1",
            booth_width_cm=300, booth_length_cm=300, booth_height_cm=250,
            booth_type="inline",
            transport=httpx.MockTransport(_handler),
        )
    )
    assert result.raw_payload_kind == "b64_json"
    assert result.image_url.startswith("/media/projects/proj-1/base_canvas/")
    assert result.image_url.endswith(".png")
    assert (result.width, result.height) == (900, 700)
    stored = Path(settings.storage_local_root) / result.storage_key
    assert stored.is_file()
    assert stored.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert len(seen) == 1  # tanpa fallback


def test_generate_edits_url_downloads_and_persists(monkeypatch):
    _with_key(monkeypatch)
    signed = "https://signed.example.com/hasil.png?token=segar"
    calls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        if request.url.path == "/v1/images/edits":
            return httpx.Response(200, json={"data": [{"url": signed}]})
        assert str(request.url) == signed
        return httpx.Response(200, content=_png_bytes(color=(10, 200, 60)))

    result = _run(
        generate_empty_booth(
            reference_bytes=_png_bytes(),
            project_id="proj-2",
            booth_width_cm=300, booth_length_cm=300, booth_height_cm=250,
            booth_type="island",
            transport=httpx.MockTransport(_handler),
        )
    )
    assert result.raw_payload_kind == "url"
    # URL signed TIDAK PERNAH disimpan; yang disimpan URL storage persist.
    assert result.image_url.startswith("/media/projects/proj-2/base_canvas/")
    assert "signed.example.com" not in result.image_url
    stored = Path(settings.storage_local_root) / result.storage_key
    assert stored.is_file()
    assert any("hasil.png" in call for call in calls)


def test_generate_falls_back_to_generations_on_unsupported_edits(monkeypatch):
    _with_key(monkeypatch)
    payload = base64.b64encode(_png_bytes()).decode("ascii")
    paths: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/v1/images/edits":
            return httpx.Response(404, json={"error": "no such endpoint"})
        assert request.url.path == "/v1/images/generations"
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "muse-image-1.0"
        assert "empty" in body["prompt"].lower()
        return httpx.Response(200, json={"data": [{"b64_json": payload}]})

    result = _run(
        generate_empty_booth(
            reference_bytes=_png_bytes(),
            project_id="proj-3",
            booth_width_cm=300, booth_length_cm=300, booth_height_cm=250,
            booth_type="peninsula",
            transport=httpx.MockTransport(_handler),
        )
    )
    assert paths == ["/v1/images/edits", "/v1/images/generations"]
    assert result.image_url.startswith("/media/projects/proj-3/base_canvas/")


def test_generate_no_fallback_on_auth_error(monkeypatch):
    _with_key(monkeypatch)
    paths: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(401, json={"error": "bad key"})

    with pytest.raises(MetaAIError) as excinfo:
        _run(
            generate_empty_booth(
                reference_bytes=_png_bytes(),
                project_id="proj-4",
                booth_width_cm=300, booth_length_cm=300, booth_height_cm=250,
                booth_type="inline",
                transport=httpx.MockTransport(_handler),
            )
        )
    assert paths == ["/v1/images/edits"]  # fail-fast, tanpa fallback
    assert excinfo.value.status_code == 401


def test_generate_no_fallback_on_timeout(monkeypatch):
    _with_key(monkeypatch)
    paths: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        raise httpx.TimeoutException("read timeout", request=request)

    with pytest.raises(MetaAIError):
        _run(
            generate_empty_booth(
                reference_bytes=_png_bytes(),
                project_id="proj-5",
                booth_width_cm=300, booth_length_cm=300, booth_height_cm=250,
                booth_type="inline",
                transport=httpx.MockTransport(_handler),
            )
        )
    assert paths == ["/v1/images/edits"]


def test_generate_rejects_corrupt_b64(monkeypatch):
    _with_key(monkeypatch)

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"b64_json": "!!!bukan-base64!!!"}]})

    with pytest.raises(MetaAIError, match="korup"):
        _run(
            generate_empty_booth(
                reference_bytes=_png_bytes(),
                project_id="proj-6",
                booth_width_cm=300, booth_length_cm=300, booth_height_cm=250,
                booth_type="inline",
                transport=httpx.MockTransport(_handler),
            )
        )


def test_generate_redacts_api_key_in_errors(monkeypatch):
    monkeypatch.setattr(settings, "model_api_key", "SECRET-KEY-123")
    monkeypatch.setattr(settings, "meta_ai_base_url", "https://api.meta.ai/v1")
    monkeypatch.setattr(settings, "meta_ai_image_model", "muse-image-1.0")
    monkeypatch.setattr(settings, "meta_ai_timeout_seconds", 30.0)

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="upstream menyebut SECRET-KEY-123 di body")

    with pytest.raises(MetaAIError) as excinfo:
        _run(
            generate_empty_booth(
                reference_bytes=_png_bytes(),
                project_id="proj-7",
                booth_width_cm=300, booth_length_cm=300, booth_height_cm=250,
                booth_type="inline",
                transport=httpx.MockTransport(_handler),
            )
        )
    assert "SECRET-KEY-123" not in str(excinfo.value)
    assert "***" in str(excinfo.value)


def test_generate_requires_configured_key(monkeypatch):
    monkeypatch.setattr(settings, "model_api_key", "")
    with pytest.raises(MetaAIError, match="MODEL_API_KEY"):
        _run(
            generate_empty_booth(
                reference_bytes=_png_bytes(),
                project_id="proj-8",
                booth_width_cm=300, booth_length_cm=300, booth_height_cm=250,
                booth_type="inline",
            )
        )


def test_load_reference_bytes_reads_media_file(monkeypatch):
    from app.services.meta_ai_image import load_reference_bytes

    refs_dir = Path(settings.storage_local_root) / "refs"
    refs_dir.mkdir(parents=True, exist_ok=True)
    target = refs_dir / "ada.png"
    target.write_bytes(_png_bytes())
    assert _run(load_reference_bytes("/media/refs/ada.png")) == _png_bytes()
    assert _run(load_reference_bytes("/media/refs/tidak-ada.png")) is None
    assert _run(load_reference_bytes(None)) is None
    # Path traversal ditolak.
    assert _run(load_reference_bytes("/media/../x.png")) is None
