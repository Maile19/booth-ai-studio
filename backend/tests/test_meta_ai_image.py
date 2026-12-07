"""Provider Meta AI muse-image-1.0: config, normalisasi PNG, prompt 2 tahap, HTTP.

Pipeline: Tahap 1 (cleanup in-place, sudut asli) -> Tahap 2 (elevasi depan +
spek proyek) -> persist. Semua HTTP dimock via `httpx.MockTransport` (tanpa
jaringan). Storage memakai root tmp sesi-test dari conftest.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
from pathlib import Path

import httpx
import pytest
from PIL import Image

from app.core.config import settings
from app.services.meta_ai_image import (
    EDITS_OUTPUT_FORMAT,
    EDITS_SIZE,
    SIMILARITY_RETRY_THRESHOLD,
    MetaAIError,
    build_dual_panel,
    build_frontview_from_raw_prompt,
    build_pass1_cleanup_prompt,
    build_pass2_frontview_prompt,
    compute_retry_timeout,
    ensure_png_bytes,
    generate_empty_booth,
    hist_corr,
    image_magic_kind,
    normalize_reference_png,
    resolve_meta_config,
    split_pass_timeout,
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
# Konfigurasi + budget timeout                                               #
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


@pytest.mark.parametrize(
    "total, expected",
    [
        (150.0, 75.0),   # default: 75 + 75 = 150 < Nginx 180
        (60.0, 30.0),
        (200.0, 75.0),   # dibatasi 75 per tahap
        (20.0, 10.0),
        (4.0, 5.0),      # bawah 5s
        ("rusak", 75.0),  # fallback total 150
    ],
)
def test_split_pass_timeout(total, expected):
    assert split_pass_timeout(total) == expected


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
# Prompt Tahap 1 vs Tahap 2                                                   #
# --------------------------------------------------------------------------- #


def test_build_pass1_cleanup_prompt_locks_angle_without_dims():
    prompt = build_pass1_cleanup_prompt(
        caption="Tech booth",
        category_slug="tech_futuristic",
        primary_style_slug="tech_futuristic",
        prompt_blueprint="LED wall, glossy floor",
        lighting_profile="neon_futuristic",
    )
    lowered = prompt.lower()
    # Kunci sudut + hapus isi + ganti positif permukaan teks/logo.
    assert "in place" in lowered
    assert "exact original camera angle" in lowered
    assert "remove only movable interior" in lowered
    assert "reception counters" in lowered
    assert "replace every logo, brand name, letter, sign and text" in lowered
    assert "identical viewpoint" in lowered
    # Kunci preservasi arsitektur & tampilan.
    assert "pixel-for-pixel" in lowered
    assert "exact wall colors" in lowered
    assert "neon strip positions" in lowered
    assert "do not add wood, timber, marble" in lowered
    assert "do not brighten" in lowered
    # Tanpa teriakan, sufiks Negative, dan token @Image.
    assert len(prompt) <= 1350
    assert "negative:" not in lowered
    assert "@image" not in lowered
    # NOL metadata katalog (anti re-skin via tag salah-klasifikasi).
    assert "LED wall" not in prompt
    assert "Tech booth" not in prompt
    assert "tech_futuristic" not in prompt
    assert "tech futuristic" not in lowered
    assert "style reference" not in lowered
    # Dimensi proyek TIDAK ikut di Tahap 1.
    assert "cm wide" not in lowered
    assert "booth type" not in lowered
    assert "front elevation" not in lowered


def test_build_pass1_ignores_all_metadata_without_slugs():
    prompt = build_pass1_cleanup_prompt()
    assert "style reference" not in prompt.lower()
    assert len(prompt) <= 1350


def test_build_pass2_frontview_prompt_injects_specs_and_style():
    prompt = build_pass2_frontview_prompt(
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
    assert "open on the front and one side" in lowered
    # Rujukan posisional natural (tanpa @Image), lantai kosong + signage blank.
    assert "the first image is the original booth" in lowered
    assert "the second image is the same booth already emptied" in lowered
    assert "re-project the second image" in lowered
    assert "straight-on eye-level front elevation" in lowered
    assert "empty floor" in lowered
    assert "blank brandless signage" in lowered
    # Kunci preservasi + NOL metadata katalog.
    assert "pixel-for-pixel" in lowered
    assert "do not add wood, timber, marble" in lowered
    assert len(prompt) <= 1350
    assert "negative:" not in lowered
    assert "@image" not in lowered
    assert "LED wall" not in prompt
    assert "tech futuristic" not in lowered
    assert "style reference" not in lowered
    assert "symmetrical left-right" not in lowered


@pytest.mark.parametrize(
    "booth_type, spatial",
    [
        ("inline", "open on the front side only"),
        ("corner", "open on the front and one side"),
        ("peninsula", "open on the front and both sides"),
        ("island", "open on all four sides"),
        ("unknown-type", "open on the front side only"),  # fallback inline
    ],
)
def test_build_pass2_frontview_prompt_spatial_per_type(booth_type, spatial):
    prompt = build_pass2_frontview_prompt(
        booth_width_cm=300, booth_length_cm=300, booth_height_cm=250,
        booth_type=booth_type,
    )
    assert spatial in prompt.lower()


def test_build_pass2_frontview_prompt_dual_panel_layout():
    prompt = build_pass2_frontview_prompt(
        booth_width_cm=300, booth_length_cm=600, booth_height_cm=250,
        booth_type="inline",
        layout="dual_panel",
    )
    lowered = prompt.lower()
    assert "two side-by-side panels" in lowered
    assert "left panel" in lowered and "original booth" in lowered
    assert "right panel" in lowered and "already emptied" in lowered
    assert "output only the single front elevation" in lowered
    assert "never the two panels" in lowered
    assert "300cm wide x 600cm deep x 250cm high" in prompt
    # Gaya yang sama: tanpa @Image, Negative, teriakan, injeksi mentah.
    assert "@image" not in lowered
    assert "negative:" not in lowered
    assert "diptych" not in lowered
    assert "pixel-for-pixel" in lowered
    assert "style reference" not in lowered
    assert len(prompt) <= 1350


def test_build_dual_panel_dimensions_and_width_cap():
    panel = build_dual_panel(
        _png_bytes(color=(200, 40, 40), size=(1200, 800)),
        _png_bytes(color=(40, 60, 200), size=(600, 900)),
    )
    assert panel.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(panel)) as img:
        assert img.format == "PNG"
        width, height = img.size
        assert width <= 1536  # cap gabungan
        assert height <= 768
        # Panel kiri merah di x=2, panel kanan biru di x=width-3.
        assert img.getpixel((2, 4))[0] > 150
        assert img.getpixel((width - 3, 4))[2] > 150


def test_build_dual_panel_rejects_garbage():
    with pytest.raises(MetaAIError):
        build_dual_panel(b"bukan gambar", _png_bytes())


# --------------------------------------------------------------------------- #
# generate_empty_booth 2 tahap (MockTransport)                                #
# --------------------------------------------------------------------------- #


def _run(coro):
    return asyncio.run(coro)


def _with_key(monkeypatch):
    monkeypatch.setattr(settings, "model_api_key", "test-key")
    monkeypatch.setattr(settings, "meta_ai_base_url", "https://api.meta.ai/v1")
    monkeypatch.setattr(settings, "meta_ai_image_model", "muse-image-1.0")
    monkeypatch.setattr(settings, "meta_ai_timeout_seconds", 30.0)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _generate_kwargs(**overrides):
    kwargs = dict(
        reference_bytes=_webp_bytes(),
        project_id="proj-1",
        booth_width_cm=300, booth_length_cm=300, booth_height_cm=250,
        booth_type="inline",
    )
    kwargs.update(overrides)
    return kwargs


def test_generate_two_passes_b64_persists_final_to_storage(monkeypatch):
    _with_key(monkeypatch)
    pass1_png = _png_bytes(color=(200, 40, 40), size=(800, 600))
    final_png = _png_bytes(color=(40, 200, 60), size=(1024, 768))
    seen: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.url.path == "/v1/images/edits"
        assert request.headers["authorization"] == "Bearer test-key"
        assert "multipart/form-data" in request.headers["content-type"]
        payload = pass1_png if len(seen) == 1 else final_png
        return httpx.Response(200, json={"data": [{"b64_json": _b64(payload)}]})

    result = _run(
        generate_empty_booth(
            **_generate_kwargs(),
            transport=httpx.MockTransport(_handler),
        )
    )
    assert len(seen) == 2  # Tahap 1 + Tahap 2 sequential
    assert result.used_text_fallback is False
    assert result.raw_payload_kind == "b64_json"
    assert result.image_url.startswith("/media/projects/proj-1/base_canvas/")
    assert result.image_url.endswith(".png")
    assert (result.width, result.height) == (1024, 768)
    stored = Path(settings.storage_local_root) / result.storage_key
    assert stored.is_file()
    assert stored.read_bytes() == final_png


def test_generate_chains_pass1_output_into_pass2(monkeypatch):
    """Bytes multipart Tahap 2 = output Tahap 1 yang dinormalisasi ulang."""
    _with_key(monkeypatch)
    pass1_png = _png_bytes(color=(11, 22, 33), size=(800, 600))
    final_png = _png_bytes(color=(44, 55, 66), size=(640, 480))
    bodies: list[bytes] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content)
        payload = pass1_png if len(bodies) == 1 else final_png
        return httpx.Response(200, json={"data": [{"b64_json": _b64(payload)}]})

    _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-chain"),
            transport=httpx.MockTransport(_handler),
        )
    )
    assert len(bodies) == 2
    expected_pass2_input = normalize_reference_png(pass1_png)
    assert expected_pass2_input in bodies[1]
    assert expected_pass2_input not in bodies[0]


def test_generate_pass2_sends_two_image_parts_with_roles(monkeypatch):
    """Tahap 2: part `image` berulang [referensi asli, struktur bersih] + prompt posisional."""
    _with_key(monkeypatch)
    bodies: list[bytes] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content)
        return httpx.Response(200, json={"data": [{"b64_json": _b64(_png_bytes())}]})

    result = _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-multi"),
            transport=httpx.MockTransport(_handler),
        )
    )
    assert len(bodies) == 2
    # Tahap 1: satu gambar.
    assert bodies[0].count(b'name="image"') == 1
    # Tahap 2: dua gambar berurutan + rujukan posisional di prompt.
    assert bodies[1].count(b'name="image"') == 2
    assert b'filename="image1_original_reference.png"' in bodies[1]
    assert b'filename="image2_cleaned_structure.png"' in bodies[1]
    assert bodies[1].index(b"image1_original_reference") < bodies[1].index(b"image2_cleaned_structure")
    assert b"The first image is the original booth" in bodies[1]
    assert b"The second image is the same booth already emptied" in bodies[1]
    assert b"@Image1" not in bodies[1] and b"@Image2" not in bodies[1]
    assert result.used_text_fallback is False


def test_generate_edits_payload_sends_verified_fields(monkeypatch):
    """Kedua tahap mengirim output_format=png + size=1792x1024 terverifikasi."""
    _with_key(monkeypatch)
    bodies: list[bytes] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content)
        return httpx.Response(200, json={"data": [{"b64_json": _b64(_png_bytes())}]})

    _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-fields"),
            transport=httpx.MockTransport(_handler),
        )
    )
    assert len(bodies) == 2
    for body in bodies:
        assert b'name="output_format"' in body
        assert EDITS_OUTPUT_FORMAT.encode() in body
        assert b'name="size"' in body
        assert EDITS_SIZE.encode() in body
        assert b"tool_enablement" not in body  # OMIT demi payload purity
    assert EDITS_OUTPUT_FORMAT == "png"
    assert EDITS_SIZE == "1792x1024"


def test_generate_generations_fallback_body_stays_minimal(monkeypatch):
    """Fallback /images/generations hanya model+prompt (tanpa field tak terverifikasi)."""
    _with_key(monkeypatch)
    payload = _b64(_png_bytes())
    seen: list[dict] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/images/edits":
            return httpx.Response(404, json={"error": "no such endpoint"})
        body = json.loads(request.content.decode("utf-8"))
        seen.append(body)
        return httpx.Response(200, json={"data": [{"b64_json": payload}]})

    result = _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-min"),
            transport=httpx.MockTransport(_handler),
        )
    )
    assert len(seen) == 2
    for body in seen:
        assert set(body.keys()) == {"model", "prompt"}
    assert result.used_text_fallback is True


def test_generate_pass2_multi_rejected_retries_dual_panel(monkeypatch):
    """400/422 pada multi-image -> retry sekali panel ganda single-image."""
    _with_key(monkeypatch)
    final_png = _png_bytes(color=(9, 9, 9), size=(640, 480))
    bodies: list[bytes] = []
    calls = {"n": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        bodies.append(request.content)
        if calls["n"] == 1:
            return httpx.Response(200, json={"data": [{"b64_json": _b64(_png_bytes())}]})
        if calls["n"] == 2:
            return httpx.Response(422, json={"error": "multiple image parts not supported"})
        return httpx.Response(200, json={"data": [{"b64_json": _b64(final_png)}]})

    result = _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-panel"),
            transport=httpx.MockTransport(_handler),
        )
    )
    assert calls["n"] == 3  # tahap1 + tahap2 multi(422) + retry panel
    retry_body = bodies[2]
    assert retry_body.count(b'name="image"') == 1
    assert b'filename="dual_panel.png"' in retry_body
    assert b"LEFT panel" in retry_body and b"RIGHT panel" in retry_body
    assert result.image_url.startswith("/media/projects/proj-panel/base_canvas/")
    assert result.used_text_fallback is False


def test_generate_pass2_timeout_falls_back_to_pass1_partial(monkeypatch):
    """Timeout Tahap 2: tanpa retry panel, output Tahap 1 dipersist parsial."""
    _with_key(monkeypatch)
    pass1 = _png_bytes(color=(99, 11, 55), size=(640, 480))
    calls = {"n": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(200, json={"data": [{"b64_json": _b64(pass1)}]})
        raise httpx.TimeoutException("read timeout", request=request)

    result = _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-t2"),
            transport=httpx.MockTransport(_handler),
        )
    )
    assert calls["n"] == 2
    assert result.partial_pass1_fallback is True
    stored = Path(settings.storage_local_root) / result.storage_key
    assert stored.read_bytes() == pass1


def test_generate_edits_url_downloads_and_persists(monkeypatch):
    _with_key(monkeypatch)
    signed = "https://signed.example.com/hasil.png?token=segar"
    calls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        if request.url.path == "/v1/images/edits":
            return httpx.Response(200, json={"data": [{"url": signed}]})
        assert str(request.url) == signed
        color = (10, 200, 60) if calls.count("GET /hasil.png") <= 1 else (200, 10, 60)
        return httpx.Response(200, content=_png_bytes(color=color))

    result = _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-2", booth_type="island"),
            transport=httpx.MockTransport(_handler),
        )
    )
    assert result.raw_payload_kind == "url"
    # URL signed TIDAK PERNAH disimpan; yang disimpan URL storage persist.
    assert result.image_url.startswith("/media/projects/proj-2/base_canvas/")
    assert "signed.example.com" not in result.image_url
    stored = Path(settings.storage_local_root) / result.storage_key
    assert stored.is_file()
    assert calls.count("POST /v1/images/edits") == 2
    assert calls.count("GET /hasil.png") == 2


def test_generate_falls_back_to_generations_on_unsupported_edits(monkeypatch):
    _with_key(monkeypatch)
    payload = _b64(_png_bytes())
    paths: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/v1/images/edits":
            return httpx.Response(404, json={"error": "no such endpoint"})
        assert request.url.path == "/v1/images/generations"
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "muse-image-1.0"
        return httpx.Response(200, json={"data": [{"b64_json": payload}]})

    result = _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-3", booth_type="peninsula"),
            transport=httpx.MockTransport(_handler),
        )
    )
    # Fallback per tahap: edits->generations di Tahap 1 DAN Tahap 2.
    assert paths == [
        "/v1/images/edits", "/v1/images/generations",
        "/v1/images/edits", "/v1/images/generations",
    ]
    assert result.image_url.startswith("/media/projects/proj-3/base_canvas/")
    assert result.used_text_fallback is True  # tidak boleh silent


def test_generate_no_fallback_on_auth_error(monkeypatch):
    _with_key(monkeypatch)
    paths: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(401, json={"error": "bad key"})

    with pytest.raises(MetaAIError) as excinfo:
        _run(
            generate_empty_booth(
                **_generate_kwargs(project_id="proj-4"),
                transport=httpx.MockTransport(_handler),
            )
        )
    assert paths == ["/v1/images/edits"]  # fail-fast + short-circuit Tahap 1
    assert excinfo.value.status_code == 401
    assert excinfo.value.pass_no == 1


def test_generate_no_fallback_on_timeout(monkeypatch):
    _with_key(monkeypatch)
    paths: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        raise httpx.TimeoutException("read timeout", request=request)

    with pytest.raises(MetaAIError) as excinfo:
        _run(
            generate_empty_booth(
                **_generate_kwargs(project_id="proj-5"),
                transport=httpx.MockTransport(_handler),
            )
        )
    assert paths == ["/v1/images/edits"]
    assert excinfo.value.pass_no == 1


def test_generate_pass2_failure_persists_pass1_as_partial(monkeypatch):
    """Mode both: Tahap 2 gagal setelah Tahap 1 sukses -> fallback parsial Tahap 1."""
    _with_key(monkeypatch)
    pass1 = _png_bytes(color=(11, 222, 33), size=(640, 480))
    calls = {"n": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(200, json={"data": [{"b64_json": _b64(pass1)}]})
        return httpx.Response(500, text="tahap 2 meledak")

    result = _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-stage2"),
            transport=httpx.MockTransport(_handler),
        )
    )
    assert calls["n"] == 2
    assert result.partial_pass1_fallback is True
    assert result.used_text_fallback is False
    stored = Path(settings.storage_local_root) / result.storage_key
    assert stored.is_file()
    assert stored.read_bytes() == pass1
    assert (result.width, result.height) == (640, 480)


def test_generate_pass1_failure_still_raises_without_persist(monkeypatch):
    """Tahap 1 gagal -> raise (tidak ada output parsial yang bisa disimpan)."""
    _with_key(monkeypatch)
    before = set(Path(settings.storage_local_root).rglob("*"))

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="tahap 1 meledak")

    with pytest.raises(MetaAIError) as excinfo:
        _run(
            generate_empty_booth(
                **_generate_kwargs(project_id="proj-stage1"),
                transport=httpx.MockTransport(_handler),
            )
        )
    assert excinfo.value.pass_no == 1
    assert excinfo.value.status_code == 500
    after = set(Path(settings.storage_local_root).rglob("*"))
    assert after == before


def test_generate_rejects_corrupt_b64(monkeypatch):
    _with_key(monkeypatch)

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"b64_json": "!!!bukan-base64!!!"}]})

    with pytest.raises(MetaAIError) as excinfo:
        _run(
            generate_empty_booth(
                **_generate_kwargs(project_id="proj-6"),
                transport=httpx.MockTransport(_handler),
            )
        )
    assert "korup" in str(excinfo.value)
    assert excinfo.value.pass_no == 1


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
                **_generate_kwargs(project_id="proj-7"),
                transport=httpx.MockTransport(_handler),
            )
        )
    assert "SECRET-KEY-123" not in str(excinfo.value)
    assert "***" in str(excinfo.value)
    assert excinfo.value.pass_no == 1


def test_generate_requires_configured_key(monkeypatch):
    monkeypatch.setattr(settings, "model_api_key", "")
    with pytest.raises(MetaAIError) as excinfo:
        _run(generate_empty_booth(**_generate_kwargs(project_id="proj-8")))
    assert "MODEL_API_KEY" in str(excinfo.value)
    assert excinfo.value.pass_no is None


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


# --------------------------------------------------------------------------- #
# Magic-byte helpers + WEBP→PNG normalization                                  #
# --------------------------------------------------------------------------- #


def test_image_magic_kind_detects_formats():
    assert image_magic_kind(_png_bytes()) == "png"
    assert image_magic_kind(_webp_bytes()) == "webp"
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), (1, 2, 3)).save(buffer, format="JPEG")
    assert image_magic_kind(buffer.getvalue()) == "jpeg"
    assert image_magic_kind(b"bukan gambar") == "unknown"


def test_ensure_png_bytes_passes_png_through_untouched():
    png = _png_bytes()
    assert ensure_png_bytes(png) is png  # tanpa re-encode


def test_ensure_png_bytes_converts_webp_to_real_png():
    out = ensure_png_bytes(_webp_bytes(color=(9, 200, 30), size=(120, 80)))
    assert out.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(out)) as img:
        assert img.format == "PNG"
        assert img.size == (120, 80)


def test_ensure_png_bytes_rejects_garbage():
    with pytest.raises(MetaAIError):
        ensure_png_bytes(b"bukan gambar sama sekali")


def test_generate_webp_output_persisted_as_real_png(monkeypatch):
    """Output API WEBP dinormalisasi: file `.png` selalu berisi PNG asli."""
    _with_key(monkeypatch)
    payload = _b64(_webp_bytes())

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"b64_json": payload}]})

    result = _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-webp"),
            transport=httpx.MockTransport(_handler),
        )
    )
    stored = Path(settings.storage_local_root) / result.storage_key
    assert stored.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert (result.width, result.height) == (900, 700)


# --------------------------------------------------------------------------- #
# hist_corr + similarity-gate retry math                                       #
# --------------------------------------------------------------------------- #


def test_hist_corr_identical_is_one_and_invalid_is_zero():
    ref = _png_bytes()
    assert hist_corr(ref, ref) == pytest.approx(1.0)
    assert hist_corr(ref, b"bukan gambar") == 0.0
    assert hist_corr(b"bukan gambar", ref) == 0.0


def test_hist_corr_disjoint_solids_score_below_threshold():
    ref = _png_bytes(color=(40, 90, 160))
    drift = _png_bytes(color=(200, 10, 60))
    assert SIMILARITY_RETRY_THRESHOLD == 0.20
    assert hist_corr(ref, drift) < SIMILARITY_RETRY_THRESHOLD


@pytest.mark.parametrize(
    "elapsed, total, expected",
    [
        (0.0, 150.0, 75.0),     # budget penuh -> cap 75/tahap
        (50.0, 150.0, 75.0),
        (90.0, 150.0, 50.0),    # 150-90-10: override per-request ketat
        (94.9, 150.0, 45.1),
        (95.0, 150.0, None),    # tepat di plafon -> tanpa retry
        (100.0, 150.0, None),
        (0.0, 60.0, 50.0),      # total kecil: jendela sisa penuh
        (10.0, 60.0, None),     # elapsed >= total-55 -> tanpa retry
        (0.0, 30.0, None),      # total 30: tak ada ruang retry aman
        ("rusak", 150.0, None),
        (-1.0, 150.0, None),
        (0.0, 0.0, None),
    ],
)
def test_compute_retry_timeout(elapsed, total, expected):
    got = compute_retry_timeout(elapsed, total)
    if expected is None:
        assert got is None
    else:
        assert got == pytest.approx(expected)


def _with_key_150(monkeypatch):
    """Budget total 150s agar similarity gate bisa terpicu (elapsed < 95)."""
    _with_key(monkeypatch)
    monkeypatch.setattr(settings, "meta_ai_timeout_seconds", 150.0)


def _scripted_clock(monkeypatch, switch_after: int, before: float, after: float):
    """Patch perf_counter: `before` untuk N panggilan pertama, lalu `after`."""
    import app.services.meta_ai_image as meta_mod

    calls = {"n": 0}

    def _fake() -> float:
        calls["n"] += 1
        return before if calls["n"] <= switch_after else after

    monkeypatch.setattr(meta_mod.time, "perf_counter", _fake)


def test_gate_retries_once_and_keeps_higher_score(monkeypatch):
    """histCorr rendah + budget aman -> SATU retry; skor tertinggi disimpan."""
    _with_key_150(monkeypatch)
    ref_color = (40, 90, 160)
    drift = _png_bytes(color=(200, 10, 60), size=(640, 480))
    fixed = _png_bytes(color=ref_color, size=(640, 480))
    calls = {"n": 0}
    timeouts: list[dict] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        timeouts.append(dict(request.extensions["timeout"]))
        if calls["n"] == 1:
            return httpx.Response(200, json={"data": [{"b64_json": _b64(_png_bytes())}]})
        payload = drift if calls["n"] == 2 else fixed
        return httpx.Response(200, json={"data": [{"b64_json": _b64(payload)}]})

    result = _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-gate",
                               reference_bytes=_png_bytes(color=ref_color)),
            transport=httpx.MockTransport(_handler),
        )
    )
    assert calls["n"] == 3  # tahap1 + tahap2 utama + SATU retry gate
    assert timeouts[2]["read"] == 75.0  # override per-request eksplisit
    stored = Path(settings.storage_local_root) / result.storage_key
    assert stored.read_bytes() == fixed  # retry (skor 1.0) mengalahkan drift
    assert result.used_text_fallback is False


def test_gate_retry_timeout_override_bounds_wall_clock(monkeypatch):
    """Retry memakai min(75, total-elapsed-10): elapsed=90 -> timeout 50s."""
    _with_key_150(monkeypatch)
    _scripted_clock(monkeypatch, switch_after=5, before=0.0, after=90.0)
    drift = _png_bytes(color=(200, 10, 60), size=(640, 480))
    calls = {"n": 0}
    timeouts: list[dict] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        timeouts.append(dict(request.extensions["timeout"]))
        payload = _png_bytes() if calls["n"] == 1 else drift
        return httpx.Response(200, json={"data": [{"b64_json": _b64(payload)}]})

    _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-budget"),
            transport=httpx.MockTransport(_handler),
        )
    )
    assert calls["n"] == 3
    assert timeouts[0]["read"] == 75.0  # default client (split 150/2)
    assert timeouts[1]["read"] == 75.0
    assert timeouts[2]["read"] == pytest.approx(50.0)  # override ketat
    # elapsed(90) + retry(50) + margin(10) = total(150): tak pernah jebol.


def test_gate_no_retry_when_similar_or_over_budget(monkeypatch):
    """Skor tinggi -> tanpa retry; elapsed >= 95 -> tanpa retry walau drift."""
    _with_key_150(monkeypatch)
    calls = {"n": 0}

    def _similar_handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json={"data": [{"b64_json": _b64(_png_bytes())}]})

    _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-calmsim"),
            transport=httpx.MockTransport(_similar_handler),
        )
    )
    assert calls["n"] == 2  # histCorr 1.0: gate diam


def test_gate_no_retry_over_budget(monkeypatch):
    _with_key_150(monkeypatch)
    _scripted_clock(monkeypatch, switch_after=5, before=0.0, after=100.0)
    drift = _png_bytes(color=(200, 10, 60), size=(640, 480))
    calls = {"n": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        payload = _png_bytes() if calls["n"] == 1 else drift
        return httpx.Response(200, json={"data": [{"b64_json": _b64(payload)}]})

    result = _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-over"),
            transport=httpx.MockTransport(_handler),
        )
    )
    assert calls["n"] == 2  # elapsed=100 >= 95: tanpa retry, output utama dipakai
    stored = Path(settings.storage_local_root) / result.storage_key
    assert stored.read_bytes() == drift


def test_gate_retry_failure_keeps_original_output(monkeypatch):
    """Retry gate yang gagal TIDAK menggugurkan output utama yang sudah ada."""
    _with_key_150(monkeypatch)
    drift = _png_bytes(color=(200, 10, 60), size=(640, 480))
    calls = {"n": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(200, json={"data": [{"b64_json": _b64(_png_bytes())}]})
        if calls["n"] == 2:
            return httpx.Response(200, json={"data": [{"b64_json": _b64(drift)}]})
        raise httpx.TimeoutException("retry timeout", request=request)

    result = _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-retryfail"),
            transport=httpx.MockTransport(_handler),
        )
    )
    assert calls["n"] == 3
    stored = Path(settings.storage_local_root) / result.storage_key
    assert stored.read_bytes() == drift


def test_gate_tie_keeps_original_output(monkeypatch):
    """Skor retry seri -> output utama dipertahankan (deterministik)."""
    _with_key_150(monkeypatch)
    drift = _png_bytes(color=(200, 10, 60), size=(640, 480))
    calls = {"n": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        payload = _png_bytes() if calls["n"] == 1 else drift
        return httpx.Response(200, json={"data": [{"b64_json": _b64(payload)}]})

    result = _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-tie"),
            transport=httpx.MockTransport(_handler),
        )
    )
    assert calls["n"] == 3
    stored = Path(settings.storage_local_root) / result.storage_key
    assert stored.read_bytes() == drift


# --------------------------------------------------------------------------- #
# Emisi log INFO booth.*                                                      #
# --------------------------------------------------------------------------- #


def test_generate_emits_structured_info_logs(monkeypatch):
    """Tiap tahap + ringkasan akhir tercatat di logger booth.meta_ai_image."""
    _with_key(monkeypatch)
    records: list[logging.LogRecord] = []

    class _Sink(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    target = logging.getLogger("booth.meta_ai_image")
    sink = _Sink(level=logging.INFO)
    target.addHandler(sink)
    try:
        _run(
            generate_empty_booth(
                **_generate_kwargs(project_id="proj-logs"),
                transport=httpx.MockTransport(
                    lambda request: httpx.Response(
                        200, json={"data": [{"b64_json": _b64(_png_bytes())}]}
                    )
                ),
            )
        )
    finally:
        target.removeHandler(sink)
    messages = [r.getMessage() for r in records if r.levelno == logging.INFO]
    assert any("Tahap 1 ok" in m and "http=200" in m for m in messages)
    assert any("Tahap 2 ok" in m and "http=200" in m for m in messages)
    assert any("base canvas ok" in m and "histCorr=" in m for m in messages)
    assert all("test-key" not in m for m in messages)  # tanpa secret


def test_configure_booth_logging_idempotent_single_handler():
    """Setup logging booth: level INFO + SATU StreamHandler, idempoten."""
    import app.main as main_mod

    booth = logging.getLogger("booth")
    saved_handlers, saved_level, saved_propagate = (
        booth.handlers[:],
        booth.level,
        booth.propagate,
    )
    try:
        booth.handlers = []
        booth.propagate = True
        main_mod._configure_booth_logging()
        main_mod._configure_booth_logging()
        streams = [h for h in booth.handlers if isinstance(h, logging.StreamHandler)]
        assert len(streams) == 1
        assert booth.level == logging.INFO
        assert booth.propagate is False
    finally:
        booth.handlers = saved_handlers
        booth.setLevel(saved_level)
        booth.propagate = saved_propagate


# --------------------------------------------------------------------------- #
# Mode preprocessing: empty / front / both + prompt front-from-raw            #
# --------------------------------------------------------------------------- #


def test_build_frontview_from_raw_prompt_specs_and_style():
    prompt = build_frontview_from_raw_prompt(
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
    assert "open on the front and one side" in lowered
    assert "straight-on eye-level front elevation" in lowered
    assert "remove only movable interior" in lowered
    assert "replace every logo" in lowered
    assert "empty floor" in lowered
    assert "blank brandless signage" in lowered
    assert "pixel-for-pixel" in lowered
    assert "do not add wood, timber, marble" in lowered
    assert "do not brighten" in lowered
    assert len(prompt) <= 1350  # fidelitas di atas ringkas
    assert "negative:" not in lowered
    assert "@image" not in lowered
    assert "LED wall" not in prompt
    assert "tech futuristic" not in lowered
    assert "style reference" not in lowered


@pytest.mark.parametrize("builder", ["pass1", "pass2", "pass2_panel", "front"])
def test_preprocess_prompts_never_inject_style_tags_adversarial(builder):
    """Booth hitam/neon bertag eco_wood: prompt BEBAS total dari tag style."""
    slugs = dict(
        caption="neon accent lighting",
        category_slug="eco_wood",
        primary_style_slug="eco_wood",
        prompt_blueprint="wooden slat walls",
        lighting_profile="warm_wood",
    )
    dims = dict(
        booth_width_cm=300, booth_length_cm=300, booth_height_cm=250,
        booth_type="inline",
    )
    if builder == "pass1":
        prompt = build_pass1_cleanup_prompt(**slugs)
    elif builder == "pass2":
        prompt = build_pass2_frontview_prompt(**dims, **slugs)
    elif builder == "pass2_panel":
        prompt = build_pass2_frontview_prompt(**dims, layout="dual_panel", **slugs)
    else:
        prompt = build_frontview_from_raw_prompt(**dims, **slugs)
    lowered = prompt.lower()
    for forbidden in ("eco wood", "eco_wood", "style reference", "neon accent lighting",
                      "wooden slat", "warm_wood"):
        assert forbidden not in lowered, f"{builder} membocorkan {forbidden!r}"
    for required in ("pixel-for-pixel", "do not add wood, timber, marble",
                     "do not brighten", "no extra objects"):
        assert required in lowered, f"{builder} kehilangan {required!r}"


def test_generate_mode_empty_single_pass_persists_cleanup(monkeypatch):
    """Mode empty: SATU panggilan Tahap 1 (sudut asli), tanpa Tahap 2."""
    _with_key(monkeypatch)
    pass1 = _png_bytes(color=(200, 40, 40), size=(800, 600))
    bodies: list[bytes] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content)
        return httpx.Response(200, json={"data": [{"b64_json": _b64(pass1)}]})

    result = _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-empty"),
            transport=httpx.MockTransport(_handler),
            mode="empty",
        )
    )
    assert len(bodies) == 1
    assert b"in place" in bodies[0]
    assert b"front elevation" not in bodies[0]
    assert result.partial_pass1_fallback is False
    assert result.image_url.startswith("/media/projects/proj-empty/base_canvas/")
    assert (result.width, result.height) == (800, 600)
    stored = Path(settings.storage_local_root) / result.storage_key
    assert stored.read_bytes() == pass1


def test_generate_mode_front_single_pass_persists_frontview(monkeypatch):
    """Mode front: SATU panggilan front-view dari referensi mentah."""
    _with_key(monkeypatch)
    front = _png_bytes(color=(40, 200, 90), size=(1024, 768))
    bodies: list[bytes] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content)
        return httpx.Response(200, json={"data": [{"b64_json": _b64(front)}]})

    result = _run(
        generate_empty_booth(
            **_generate_kwargs(project_id="proj-front"),
            transport=httpx.MockTransport(_handler),
            mode="front",
        )
    )
    assert len(bodies) == 1
    assert bodies[0].count(b'name="image"') == 1  # satu gambar referensi
    assert b"front elevation" in bodies[0]
    assert b"300cm wide x 300cm deep x 250cm high" in bodies[0]
    assert result.partial_pass1_fallback is False
    assert (result.width, result.height) == (1024, 768)
    stored = Path(settings.storage_local_root) / result.storage_key
    assert stored.read_bytes() == front


def test_generate_mode_front_failure_tags_pass2(monkeypatch):
    """Mode front gagal: pass_no=2 agar warning rute menyebut tampak depan."""
    _with_key(monkeypatch)

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="front meledak")

    with pytest.raises(MetaAIError) as excinfo:
        _run(
            generate_empty_booth(
                **_generate_kwargs(project_id="proj-front-fail"),
                transport=httpx.MockTransport(_handler),
                mode="front",
            )
        )
    assert excinfo.value.pass_no == 2


def test_generate_invalid_mode_rejected_without_http(monkeypatch):
    _with_key(monkeypatch)
    calls = {"n": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json={"data": [{"b64_json": _b64(_png_bytes())}]})

    with pytest.raises(MetaAIError, match="mode preprocessing tidak dikenal"):
        _run(
            generate_empty_booth(
                **_generate_kwargs(project_id="proj-badmode"),
                transport=httpx.MockTransport(_handler),
                mode="diagonal",
            )
        )
    assert calls["n"] == 0


@pytest.mark.parametrize("mode", ["empty", "front", "both"])
def test_provider_payload_never_contains_style_tags(monkeypatch, mode):
    """Payload multipart ke provider BEBAS tag style di semua mode."""
    _with_key(monkeypatch)
    bodies: list[bytes] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content)
        return httpx.Response(200, json={"data": [{"b64_json": _b64(_png_bytes())}]})

    _run(
        generate_empty_booth(
            **_generate_kwargs(
                project_id=f"proj-noleak-{mode}",
                caption="neon accent lighting",
                category_slug="eco_wood",
                primary_style_slug="eco_wood",
                prompt_blueprint="wooden slat walls",
                lighting_profile="warm_wood",
            ),
            transport=httpx.MockTransport(_handler),
            mode=mode,
        )
    )
    assert bodies, "tidak ada request terkirim"
    for body in bodies:
        lowered = body.lower()
        for forbidden in (b"eco wood", b"eco_wood", b"style reference",
                          b"neon accent lighting", b"wooden slat"):
            assert forbidden not in lowered
        assert b"pixel-for-pixel" in lowered
