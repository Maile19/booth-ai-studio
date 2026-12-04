"""Tahap 4: apply-reference, PromptEnhancer, AIProvider (mock + Replicate), SSRF, E2E render."""
from __future__ import annotations

import asyncio
import io
import json
import sqlite3
import time
from pathlib import Path

import httpx
from PIL import Image

from app.core.config import settings
from app.services.ai_renderer import (
    MockRenderAdapter,
    ExternalHTTPRenderAdapter,
    _is_allowed_target,
    get_render_adapter,
)

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def make_png(width: int = 32, height: int = 24, color=(30, 64, 120, 255)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _storage_path(url: str) -> Path:
    assert url.startswith("/media/"), url
    return Path(settings.storage_local_root) / url[len("/media/"):]


def _create_project(client, headers, title="Booth Test", reference_id: str | None = None) -> dict:
    payload = {
        "title": title,
        "booth_width_cm": 300,
        "booth_length_cm": 300,
        "booth_height_cm": 250,
        "booth_type": "inline",
        "lighting_preset": "expo_bright",
    }
    if reference_id:
        payload["reference_id"] = reference_id
    res = client.post("/api/projects", json=payload, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()


def _wait_job(client, headers, job_id: str, timeout_s: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout_s
    last: dict = {}
    while time.monotonic() < deadline:
        res = client.get(f"/api/render-jobs/{job_id}", headers=headers)
        assert res.status_code == 200, res.text
        last = res.json()
        if last["status"] in {"done", "failed", "canceled"}:
            return last
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} tidak selesai dalam {timeout_s}s (akhir: {last})")


# --------------------------------------------------------------------------- 1
def test_apply_reference_persists_across_reload(client, auth_headers):
    project = _create_project(client, auth_headers)
    assert project["reference_id"] is None

    res = client.post(
        f"/api/projects/{project['id']}/apply-reference",
        json={"reference_id": "ref-1"},
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["reference_id"] == "ref-1"
    assert body["reference_image_url"] == "/media/refs/ref-1.png"

    # "reload" halaman: fetch proyek ulang (lewat dua kali, untuk memastikan stabil)
    for _ in range(2):
        again = client.get(f"/api/projects/{project['id']}", headers=auth_headers)
        assert again.status_code == 200
        assert again.json()["reference_id"] == "ref-1"
        assert again.json()["reference_image_url"] == "/media/refs/ref-1.png"

    # apply ulang referensi lain menggantikan yang lama (tetap persisten)
    swapped = client.post(
        f"/api/projects/{project['id']}/apply-reference",
        json={"reference_id": "ref-2"},
        headers=auth_headers,
    )
    assert swapped.status_code == 200
    assert swapped.json()["reference_image_url"] == "/media/refs/ref-2.png"

    listed = client.get(f"/api/projects/{project['id']}", headers=auth_headers).json()
    assert listed["reference_id"] == "ref-2"


def test_apply_reference_rejects_unknown_and_pending(client, auth_headers):
    project = _create_project(client, auth_headers)

    unknown = client.post(
        f"/api/projects/{project['id']}/apply-reference",
        json={"reference_id": "ref-tidak-ada"},
        headers=auth_headers,
    )
    assert unknown.status_code == 400

    pending = client.post(
        f"/api/projects/{project['id']}/apply-reference",
        json={"reference_id": "ref-pending"},
        headers=auth_headers,
    )
    assert pending.status_code == 400

    missing_project = client.post(
        "/api/projects/project-tidak-ada/apply-reference",
        json={"reference_id": "ref-1"},
        headers=auth_headers,
    )
    assert missing_project.status_code == 404


# --------------------------------------------------------------------------- 2
def test_prompt_enhancer_uses_project_reference_and_layer_context(client, auth_headers, db_path):
    project = _create_project(client, auth_headers, title="Booth Kosmetik Premium")
    applied = client.post(
        f"/api/projects/{project['id']}/apply-reference",
        json={"reference_id": "ref-1"},
        headers=auth_headers,
    )
    assert applied.status_code == 200

    # Satu aset + satu pemasangan di kanvas -> konteks "layer" terwakili
    connection = sqlite3.connect(db_path)
    try:
        user_id = connection.execute(
            "SELECT id FROM users WHERE email = 'user@booth.ai'"
        ).fetchone()[0]
        asset_id = "asset-test-1"
        connection.execute(
            """INSERT INTO user_assets
               (id, user_id, name, category, original_url, nobg_png_url,
                dim_length_cm, dim_width_cm, dim_height_cm, estimated_unit_price)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (asset_id, user_id, "Meja kayu", "table", "/media/a.png", "/media/a.png",
             40, 80, 75, 150000),
        )
        connection.execute(
            """INSERT INTO canvas_placements
               (id, project_id, asset_id, pos_x_px, pos_y_px, width_px, height_px,
                scale_ratio, rotation_deg, z_index, flip_x, is_locked)
               VALUES (?, ?, ?, 10, 20, 200, 300, 1.0, 0, 1, 0, 0)""",
            ("placement-test-1", project["id"], asset_id),
        )
        connection.commit()
    finally:
        connection.close()

    res = client.post(
        "/api/ai/enhance-prompt",
        json={
            "project_id": project["id"],
            "prompt_raw": "meja kayu dengan decor bunga",
            "lighting_preset": "warm_gallery",
        },
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["mode"] == "mock"
    assert data["provider"] == "mock"
    assert data["fallback_reason"] is None

    brief = data["context_brief"] or ""
    assert "Booth Kosmetik Premium" in brief                     # metadata proyek
    assert "300x300x250 cm" in brief                             # dimensi booth
    assert "referensi kurasi: Referensi teknis minimalis 1" in brief  # referensi
    assert "1 pemasangan dari 1 aset" in brief                    # layer/kanvas

    # Prompt hasil memakai konteks, bukan sekadar preset
    assert "meja kayu dengan decor bunga" in data["prompt_enhanced"]
    assert "referensi kurasi" in data["prompt_enhanced"]
    assert "1 pemasangan dari 1 aset" in data["prompt_enhanced"]


def test_prompt_enhancer_without_project_and_not_found(client, auth_headers):
    no_project = client.post(
        "/api/ai/enhance-prompt",
        json={"prompt_raw": "booth sederhana", "lighting_preset": "expo_bright"},
        headers=auth_headers,
    )
    assert no_project.status_code == 200
    assert no_project.json()["provider"] == "mock"
    assert no_project.json()["context_brief"] is None
    assert "booth sederhana" in no_project.json()["prompt_enhanced"]

    missing = client.post(
        "/api/ai/enhance-prompt",
        json={"project_id": "project-tidak-ada", "prompt_raw": "x"},
        headers=auth_headers,
    )
    assert missing.status_code == 404


# --------------------------------------------------------------------------- 3
def test_mock_adapter_png_valid_and_deterministic():
    composite = make_png()

    async def _run():
        adapter = MockRenderAdapter()
        first = await adapter.render(
            composite, None, None, "raw", "enhanced", "tech_neon", 0.9, "job-deterministic"
        )
        second = await adapter.render(
            composite, None, None, "raw", "enhanced", "tech_neon", 0.9, "job-deterministic"
        )
        forced = await MockRenderAdapter(forced_reason="forced_mock").render(
            composite, None, None, "raw", "enhanced", "expo_bright", 0.85, "job-forced"
        )
        return first, second, forced

    first, second, forced = asyncio.run(_run())

    for result in (first, second, forced):
        assert result.provider == "mock"
        assert result.mode == "mock"
        assert result.output_png_url.startswith("/media/")
        assert _storage_path(result.output_png_url).exists()

    # Deterministik: input + job id sama -> file sama
    assert first.output_png_url == second.output_png_url
    data = _storage_path(first.output_png_url).read_bytes()
    assert data == _storage_path(second.output_png_url).read_bytes()
    assert data.startswith(PNG_MAGIC)
    assert len(data) > 100
    Image.open(io.BytesIO(data)).verify()

    # Fallback wajib disebutkan saat dimaksa mock
    assert forced.fallback_reason == "forced_mock"


# --------------------------------------------------------------------------- 4
def test_replicate_success_returns_png_output():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            captured["body"] = json.loads(request.content)
            return httpx.Response(201, json={"id": "pred_123", "status": "starting"})
        captured["polled"] = True
        return httpx.Response(
            200, json={"id": "pred_123", "status": "succeeded", "output": "https://cdn.example/out.png"}
        )

    adapter = ExternalHTTPRenderAdapter(
        "black-forest-labs/flux-2-pro:abc123def",
        "test-key",
        transport=httpx.MockTransport(handler),
        poll_interval=0.001,
        max_poll_seconds=5,
    )
    result = asyncio.run(
        adapter.render(
            make_png(), None, None,
            "raw prompt", "enhanced prompt", "expo_bright", 0.85, "job-replicate-ok",
        )
    )

    assert captured.get("polled") is True
    assert result.provider == "replicate"
    assert result.mode == "replicate"
    assert result.fallback_reason is None
    assert result.output_png_url == "https://cdn.example/out.png"
    assert captured["body"]["version"] == "abc123def"
    assert captured["body"]["input"]["prompt"] == "enhanced prompt"
    assert captured["body"]["input"]["image"].startswith("data:image/png;base64,")


def test_replicate_http_error_falls_back_with_reason():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(402, json={"detail": "insufficient credits"})

    adapter = ExternalHTTPRenderAdapter(
        "owner/model:version123",
        "test-key",
        transport=httpx.MockTransport(handler),
        poll_interval=0.001,
    )
    result = asyncio.run(
        adapter.render(
            make_png(), None, None, "raw", "enhanced", "expo_bright", 0.85, "job-replicate-402"
        )
    )

    assert result.provider == "mock"
    assert result.mode == "mock"
    assert result.fallback_reason is not None
    assert "replicate" in result.fallback_reason
    assert "402" in result.fallback_reason
    assert _storage_path(result.output_png_url).exists()


def test_replicate_prediction_failed_falls_back_with_reason():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(201, json={"id": "pred_fail", "status": "starting"})
        return httpx.Response(200, json={"status": "failed", "error": "model crashed"})

    adapter = ExternalHTTPRenderAdapter(
        "owner/model:version123",
        "test-key",
        transport=httpx.MockTransport(handler),
        poll_interval=0.001,
    )
    result = asyncio.run(
        adapter.render(
            make_png(), None, None, "raw", "enhanced", "expo_bright", 0.85, "job-replicate-fail"
        )
    )

    assert result.provider == "mock"
    assert result.fallback_reason is not None
    assert "failed" in result.fallback_reason
    assert "model crashed" in result.fallback_reason


def test_get_render_adapter_respects_force_mock(monkeypatch):
    monkeypatch.setattr(settings, "ai_render_force_mock", True)
    adapter = get_render_adapter()
    assert isinstance(adapter, MockRenderAdapter)
    assert adapter.forced_reason == "forced_mock"


# --------------------------------------------------------------------------- 5
def test_ssrf_blocks_private_inside_running_loop():
    async def _run() -> bool:
        # Di dalam event loop aktif: sisa asyncio.run() akan memicu RuntimeError.
        assert await _is_allowed_target("http://127.0.0.1:8001/api/render") is False
        assert await _is_allowed_target("http://169.254.169.254/latest/meta-data/") is False
        assert await _is_allowed_target("http://[::1]:8000/") is False
        assert await _is_allowed_target("ftp://example.com/x") is False
        assert await _is_allowed_target("bukan-url") is False
        return True

    assert asyncio.run(_run()) is True


def test_ssrf_public_allowed(monkeypatch):
    import app.services.ai_renderer as renderer

    monkeypatch.setattr(
        renderer.socket,
        "getaddrinfo",
        lambda host, port, *args, **kwargs: [(2, 1, 6, "", ("93.184.216.34", port or 443))],
    )
    assert asyncio.run(_is_allowed_target("https://api.replicate.com/v1/predictions")) is True

    # Satu IP privat saja sudah menolak (DNS mengembalikan campuran)
    monkeypatch.setattr(
        renderer.socket,
        "getaddrinfo",
        lambda host, port, *args, **kwargs: [
            (2, 1, 6, "", ("93.184.216.34", port or 443)),
            (2, 1, 6, "", ("127.0.0.1", port or 443)),
        ],
    )
    assert asyncio.run(_is_allowed_target("https://api.replicate.com/v1/predictions")) is False


# --------------------------------------------------------------------------- 6
def test_render_e2e_png_header(client, auth_headers):
    project = _create_project(client, auth_headers)

    accepted = client.post(
        f"/api/projects/{project['id']}/render",
        data={
            "prompt_raw": "booth eksposur glowing",
            "prompt_enhanced": "Photorealistic booth, expo bright, 8k",
            "strictness_level": "0.85",
            "lighting_preset": "expo_bright",
        },
        files={
            "composite": ("composite.png", make_png(64, 48, (15, 23, 42, 255)), "image/png"),
            "protection_mask": ("mask.png", make_png(64, 48, (0, 0, 0, 0)), "image/png"),
            "layout_guide": ("layout.png", make_png(64, 48, (255, 255, 255, 255)), "image/png"),
        },
        headers=auth_headers,
    )
    assert accepted.status_code == 202, accepted.text
    job_id = accepted.json()["job_id"]

    job = _wait_job(client, auth_headers, job_id)
    assert job["status"] == "done"
    assert job["provider"] == "mock"
    assert job["fallback_reason"] == "forced_mock"
    assert job["output_png_url"]

    data = _storage_path(job["output_png_url"]).read_bytes()
    assert data.startswith(PNG_MAGIC)
    assert len(data) > 100
    Image.open(io.BytesIO(data)).verify()

    # Artifact juga bisa diambil lewat endpoint /media
    media = client.get(job["output_png_url"])
    assert media.status_code == 200
    assert media.content.startswith(PNG_MAGIC)


def test_render_e2e_invalid_composite_fails_job(client, auth_headers):
    project = _create_project(client, auth_headers)
    accepted = client.post(
        f"/api/projects/{project['id']}/render",
        data={"prompt_raw": "booth", "lighting_preset": "expo_bright"},
        files={"composite": ("composite.png", b"bukan-png", "image/png")},
        headers=auth_headers,
    )
    assert accepted.status_code == 202

    job = _wait_job(client, auth_headers, accepted.json()["job_id"])
    assert job["status"] == "failed"
    assert job["error_message"] and "PNG" in job["error_message"]