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
from pathlib import Path

import httpx
import pytest
from PIL import Image

from app.core.config import settings
from app.services.meta_ai_image import (
    MetaAIError,
    build_dual_panel,
    build_pass1_cleanup_prompt,
    build_pass2_frontview_prompt,
    generate_empty_booth,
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
    # Kunci sudut + hapus isi.
    assert "in place" in lowered
    assert "strictly lock the exact original camera angle" in lowered
    assert "do not rotate, reframe, or re-project" in lowered
    assert "remove 100% of movable" in lowered
    assert "third-party logos" in lowered
    # Kunci warna & material: tanpa recolor/redesain.
    assert "color & material lock" in lowered
    assert "hex-faithful" in lowered
    assert "no recoloring, no hue shift, no saturation change" in lowered
    assert "do not redesign, restyle, or redecorate" in lowered
    assert "recolored surfaces" in lowered
    # DNA gaya ikut; dimensi proyek TIDAK ikut di Tahap 1.
    assert "tech_futuristic" in prompt
    assert "LED wall" in prompt
    assert "cm wide" not in lowered
    assert "booth type" not in lowered
    assert "front elevation" not in lowered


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
    assert "corner booth type" in lowered
    assert "open on the front and one side" in lowered
    assert "tech_futuristic" in prompt
    assert "LED wall" in prompt
    # Geometri ortografik TANPA simetri kiri-kanan (aman untuk Corner).
    assert "orthographic straight-on front elevation" in lowered
    assert "flat horizontal floor baseline" in lowered
    assert "vertical walls parallel to frame edges" in lowered
    assert "symmetrical left-right" not in lowered
    # Jangkar ganda: @Image1 otoritas visual, @Image2 geometri bersih.
    assert "@image1" in lowered and "original reference" in lowered
    assert "@image2" in lowered and "already emptied" in lowered
    assert "anchor every color zone" in lowered
    assert "re-project @image2" in lowered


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
    assert "left panel" in lowered and "original reference" in lowered
    assert "right panel" in lowered and "already emptied" in lowered
    assert "output only the single front elevation" in lowered
    assert "diptych" in lowered
    assert "@image1" not in lowered  # varian panel tidak memakai label @Image
    assert "300cm wide x 600cm deep x 250cm high" in prompt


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
    """Tahap 2: part `image` berulang [referensi asli, struktur bersih] + @Image."""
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
    # Tahap 2: dua gambar berurutan + label peran di prompt.
    assert bodies[1].count(b'name="image"') == 2
    assert b'filename="image1_original_reference.png"' in bodies[1]
    assert b'filename="image2_cleaned_structure.png"' in bodies[1]
    assert bodies[1].index(b"image1_original_reference") < bodies[1].index(b"image2_cleaned_structure")
    assert b"@Image1" in bodies[1] and b"@Image2" in bodies[1]
    assert result.used_text_fallback is False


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


def test_generate_pass2_timeout_does_not_retry_panel(monkeypatch):
    """Timeout Tahap 2 fail-fast: tanpa retry panel, pass_no=2."""
    _with_key(monkeypatch)
    calls = {"n": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(200, json={"data": [{"b64_json": _b64(_png_bytes())}]})
        raise httpx.TimeoutException("read timeout", request=request)

    with pytest.raises(MetaAIError) as excinfo:
        _run(
            generate_empty_booth(
                **_generate_kwargs(project_id="proj-t2"),
                transport=httpx.MockTransport(_handler),
            )
        )
    assert excinfo.value.pass_no == 2
    assert calls["n"] == 2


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


def test_generate_pass2_failure_tags_stage2_and_persists_nothing(monkeypatch):
    _with_key(monkeypatch)
    before = set(Path(settings.storage_local_root).rglob("*"))
    calls = {"n": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(200, json={"data": [{"b64_json": _b64(_png_bytes())}]})
        return httpx.Response(500, text="tahap 2 meledak")

    with pytest.raises(MetaAIError) as excinfo:
        _run(
            generate_empty_booth(
                **_generate_kwargs(project_id="proj-stage2"),
                transport=httpx.MockTransport(_handler),
            )
        )
    assert excinfo.value.pass_no == 2
    assert excinfo.value.status_code == 500
    assert calls["n"] == 2
    after = set(Path(settings.storage_local_root).rglob("*"))
    assert after == before  # output Tahap 1 tidak pernah dipersist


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
