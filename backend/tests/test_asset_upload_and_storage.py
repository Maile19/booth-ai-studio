"""Unit tests for production local storage support, Replicate BG removal, and upload fallback."""
from __future__ import annotations

import asyncio
import base64
import io
import json
from pathlib import Path

import httpx
from PIL import Image

from app.core.config import settings
from app.services import bg_removal
from app.storage import get_storage
from app.storage.local import LocalStorage


def _make_jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), (180, 120, 90)).save(buf, format="JPEG")
    return buf.getvalue()


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (32, 32), (0, 200, 100, 128)).save(buf, format="PNG")
    return buf.getvalue()


def test_get_storage_allows_local_in_production(monkeypatch, tmp_path: Path):
    get_storage.cache_clear()
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "storage_backend", "local")
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path / "media"))
    try:
        storage = get_storage()
        assert isinstance(storage, LocalStorage)
        assert storage.public_url("assets/u1/item.jpg") == "/media/assets/u1/item.jpg"
    finally:
        get_storage.cache_clear()


def test_replicate_bg_removal_polls_and_downloads_png(monkeypatch):
    jpeg = _make_jpeg_bytes()
    png = _make_png_bytes()
    seen_requests: list[tuple[str, str, dict[str, str], bytes]] = []
    poll_count = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(
            (request.method, str(request.url), dict(request.headers), request.content)
        )
        if request.method == "POST" and str(request.url).endswith("/predictions"):
            return httpx.Response(
                201,
                json={
                    "id": "pred-123",
                    "status": "starting",
                    "urls": {"get": "https://api.replicate.com/v1/predictions/pred-123"},
                },
            )
        if request.method == "GET" and str(request.url) == "https://api.replicate.com/v1/predictions/pred-123":
            poll_count["n"] += 1
            if poll_count["n"] == 1:
                return httpx.Response(
                    200,
                    json={
                        "id": "pred-123",
                        "status": "processing",
                        "urls": {"get": "https://api.replicate.com/v1/predictions/pred-123"},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "id": "pred-123",
                    "status": "succeeded",
                    "output": "https://replicate.delivery/pbxt/output-nobg.png",
                },
            )
        if request.method == "GET" and str(request.url) == "https://replicate.delivery/pbxt/output-nobg.png":
            return httpx.Response(200, content=png, headers={"content-type": "image/png"})
        return httpx.Response(404)

    monkeypatch.setattr(
        settings,
        "bg_removal_api_url",
        "https://api.replicate.com/v1/models/bria/remove-background/predictions",
    )
    monkeypatch.setattr(settings, "bg_removal_api_key", "r8_test_key")

    transport = httpx.MockTransport(handler)
    result = asyncio.run(
        bg_removal.remove_background(
            jpeg,
            "images.jpeg",
            "image/jpeg",
            transport=transport,
            max_poll_seconds=5.0,
            poll_interval=0.0,
        )
    )

    assert result.status == "done"
    assert result.png_bytes == png
    assert poll_count["n"] == 2

    method, url, headers, body = seen_requests[0]
    assert method == "POST"
    assert url == "https://api.replicate.com/v1/models/bria/remove-background/predictions"
    assert headers.get("prefer") == "wait=60"
    assert headers.get("authorization") == "Bearer r8_test_key"
    payload = json.loads(body.decode("utf-8"))
    expected_b64 = base64.b64encode(jpeg).decode("ascii")
    assert payload == {"input": {"image": f"data:image/jpeg;base64,{expected_b64}"}}


def test_replicate_bg_removal_failed_status_degrades_gracefully(monkeypatch):
    jpeg = _make_jpeg_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"id": "pred-err", "status": "failed", "error": "upstream model error"},
        )

    monkeypatch.setattr(
        settings,
        "bg_removal_api_url",
        "https://api.replicate.com/v1/models/bria/remove-background/predictions",
    )
    monkeypatch.setattr(settings, "bg_removal_api_key", "r8_test_key")

    result = asyncio.run(
        bg_removal.remove_background(
            jpeg,
            "images.jpeg",
            "image/jpeg",
            transport=httpx.MockTransport(handler),
            poll_interval=0.0,
        )
    )

    assert result.status == "failed"
    assert result.png_bytes is None
    assert "upstream model error" in (result.reason or "")


def test_non_replicate_bg_removal_preserves_multipart(monkeypatch):
    jpeg = _make_jpeg_bytes()
    png = _make_png_bytes()
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["content_type"] = request.headers.get("content-type", "")
        captured["body_preview"] = request.content[:200].decode("latin-1")
        return httpx.Response(200, content=png, headers={"content-type": "image/png"})

    monkeypatch.setattr(settings, "bg_removal_api_url", "https://bg.example.com/remove")
    monkeypatch.setattr(settings, "bg_removal_api_key", "custom-key")

    result = asyncio.run(
        bg_removal.remove_background(
            jpeg,
            "chair.jpg",
            "image/jpeg",
            transport=httpx.MockTransport(handler),
        )
    )

    assert result.status == "done"
    assert result.png_bytes == png
    assert captured["content_type"].startswith("multipart/form-data")
    assert 'name="image"' in captured["body_preview"]


def test_upload_asset_succeeds_in_production_local_when_bg_removal_fails(
    client, auth_headers, monkeypatch
):
    get_storage.cache_clear()
    monkeypatch.setattr(settings, "environment", "production")

    async def failing_bg_removal(data: bytes, filename: str, content_type: str):
        return bg_removal.BgRemovalResult(status="failed", reason="timeout ke API background removal")

    monkeypatch.setattr("app.api.routes.assets.remove_background", failing_bg_removal)

    created_id: str | None = None
    try:
        res = client.post(
            "/api/assets",
            headers=auth_headers,
            files={"file": ("images.jpeg", _make_jpeg_bytes(), "image/jpeg")},
            data={
                "name": "kursi futura",
                "category": "furniture_seating",
                "category_slug": "furniture_seating",
                "placement_zone": "floor",
                "dim_length_cm": "50",
                "dim_width_cm": "45",
                "dim_height_cm": "95",
                "estimated_unit_price": "25000",
            },
        )
        assert res.status_code == 201, res.text
        body = res.json()
        created_id = body["id"]
        assert body["name"] == "kursi futura"
        assert body["category_slug"] == "furniture_seating"
        assert body["placement_zone"] == "floor"
        assert body["estimated_unit_price"] == 25000
        assert body["original_url"].startswith("/media/assets/")
        assert body["nobg_png_url"] is None
        assert body["bg_removal_status"] == "skipped"
        assert body["bg_removal_reason"] == "Background removal dijalankan di browser (atau dilewati)"
    finally:
        if created_id:
            del_res = client.delete(f"/api/assets/{created_id}", headers=auth_headers)
            assert del_res.status_code == 204
        get_storage.cache_clear()
