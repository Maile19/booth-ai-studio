"""Kebijakan tampak depan (front-view only) untuk seluruh ingesti referensi.

Cakupan:
  * Pengayaan query harvester: bias tampak depan, tanpa duplikasi istilah.
  * Gate `check_front_view`: hanya front_straight lolos; samping/sudut/
    atas-isometrik/closeup/unknown ditolak; gagal Vision fail-closed.
  * `_store_reference` menolak TANPA insert DB dan TANPA file orphan.
  * Upload multi-file: sukses parsial (1 diterima + 1 ditolak) dengan
    hasil per-file; ingest URL menolak non-front-view.
"""
from __future__ import annotations

import asyncio
import io
import json
import uuid
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import CuratedReference
from app.services import reference_classifier, reference_harvester
from app.services.reference_classifier import (
    NON_FRONT_VIEW_LOG_PREFIX,
    NonFrontViewError,
    check_front_view,
)
from app.storage import get_storage


def _png_bytes(color=(30, 120, 90), size=(800, 600), variant: int = 0) -> bytes:
    image = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(image)
    if variant % 3 == 0:
        draw.rectangle([size[0] // 5, size[1] // 5, size[0] * 4 // 5, size[1] // 2], fill=(255, 255, 255))
    elif variant % 3 == 1:
        draw.ellipse([size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4], fill=(255, 255, 255))
    else:
        draw.polygon(
            [(size[0] // 2, size[1] // 5), (size[0] * 4 // 5, size[1] * 4 // 5), (size[0] // 5, size[1] * 4 // 5)],
            fill=(255, 255, 255),
        )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _allow_front_view():
    async def _gate(image_bytes: bytes | None) -> dict:
        return {
            "camera_angle": "front_straight",
            "is_front_view": True,
            "is_exhibition_booth": True,
            "viewpoint_confidence": 0.95,
            "booth_confidence": 0.95,
            "rejection_reason": None,
        }

    return _gate


def _reject_gate(camera_angle: str, confidence: float = 0.9):
    async def _gate(image_bytes: bytes | None) -> dict:
        return {
            "camera_angle": camera_angle,
            "is_front_view": False,
            "viewpoint_confidence": confidence,
            "rejection_reason": f"Ditolak: gambar bukan tampak depan (terdeteksi: {camera_angle})",
        }

    return _gate


def _reference_count(db_path) -> int:
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    try:
        with Session(engine) as session:
            return len(session.scalars(select(CuratedReference.id)).all())
    finally:
        engine.dispose()


# --------------------------------------------------------------------------- #
# Pengayaan query                                                             #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "keyword, expected_suffix",
    [
        ("minimalist booth", reference_harvester.FRONT_VIEW_QUERY_SUFFIX),
        ("eco wood booth front view", None),
        ("industrial booth FRONTAL elevation", None),
        ("luxury booth straight on", None),
        ("cosmetic booth tampak depan", None),
    ],
)
def test_enrich_search_query_adds_front_view_bias_without_duplicates(keyword, expected_suffix):
    enriched = reference_harvester.enrich_search_query(keyword)
    assert enriched.startswith(keyword)
    if expected_suffix is None:
        assert enriched == keyword
    else:
        assert enriched.endswith(expected_suffix)
        assert enriched.lower().count("front view") == 1


# --------------------------------------------------------------------------- #
# Gate: matriks sudut (tanpa jaringan; gateway dimock)                       #
# --------------------------------------------------------------------------- #


def _mock_gateway(monkeypatch, raw: str | None):
    async def _fake_post(**kwargs):
        return raw

    monkeypatch.setattr(reference_classifier, "post_chat_completion", _fake_post)
    monkeypatch.setattr(
        reference_classifier, "resolve_vision_config", lambda: ("http://gateway", None, "m", 5.0)
    )


@pytest.mark.parametrize(
    "angle, is_front",
    [
        ("front_straight", True),
        ("side_view", False),
        ("angled_corner", False),
        ("top_down_isometric", False),
        ("closeup", False),
        ("unknown", False),
        ("Front Elevation", True),  # alias longgar dari model
        ("Tiga/empat sudut", False),  # tidak dikenal -> unknown -> ditolak
    ],
)
def test_check_front_view_angle_matrix(monkeypatch, angle, is_front):
    raw = json.dumps(
        {
            "camera_angle": angle,
            "is_front_view": is_front,
            "is_exhibition_booth": True,
            "viewpoint_confidence": 0.88,
            "booth_confidence": 0.88,
            "rejection_reason": None if is_front else "miring",
        }
    )
    _mock_gateway(monkeypatch, raw)
    result = asyncio.run(check_front_view(_png_bytes()))
    assert result["is_front_view"] is is_front
    if is_front:
        assert result["camera_angle"] == "front_straight"
        assert result["rejection_reason"] is None
    else:
        assert result["rejection_reason"] and "bukan tampak depan" in result["rejection_reason"]
        assert 0.0 <= result["viewpoint_confidence"] <= 1.0


def test_check_front_view_fail_closed_on_gateway_failure(monkeypatch):
    _mock_gateway(monkeypatch, None)
    result = asyncio.run(check_front_view(_png_bytes()))
    assert result["is_front_view"] is False
    assert result["camera_angle"] == "unknown"
    assert result["rejection_reason"]


def test_check_front_view_fail_closed_on_invalid_json(monkeypatch):
    _mock_gateway(monkeypatch, "bukan json sama sekali")
    assert asyncio.run(check_front_view(_png_bytes()))["is_front_view"] is False


# --------------------------------------------------------------------------- #
# Penolakan: tanpa insert DB, tanpa file orphan                               #
# --------------------------------------------------------------------------- #


def test_store_reference_rejects_non_front_view_without_db_or_files(db_path, monkeypatch):
    monkeypatch.setattr(reference_classifier, "check_front_view", _reject_gate("angled_corner"))
    before = _reference_count(db_path)
    storage_root = Path(settings.storage_local_root).resolve()
    with pytest.raises(NonFrontViewError):
        asyncio.run(
            reference_harvester._store_reference(
                data=_png_bytes(variant=2),
                filename="rejected-angle.png",
                source_url=None,
                caption="rejected",
                auto_approve=True,
                auto_classify=False,
            )
        )
    assert _reference_count(db_path) == before
    # Tidak ada berkas WebP baru yang tertinggal dari bytes yang ditolak.
    import hashlib

    digest = hashlib.sha256(_png_bytes(variant=2)).hexdigest()
    assert not (storage_root / "references" / "full" / f"{digest}.webp").exists()
    assert not (storage_root / "references" / "thumbs" / f"{digest}.webp").exists()


def test_store_reference_accepts_front_view(db_path, monkeypatch):
    monkeypatch.setattr(reference_classifier, "check_front_view", _allow_front_view())
    storage = get_storage()
    suffix = uuid.uuid4().hex[:8]
    try:
        result = asyncio.run(
            reference_harvester._store_reference(
                data=_png_bytes((200, 40, 40), variant=1),
                filename=f"accepted-{suffix}.png",
                source_url=None,
                caption=f"fv-accept-{suffix}",
                auto_approve=True,
                auto_classify=False,
            )
        )
        assert result["kind"] == "created"
        url = asyncio.run(storage.save(f"references/full/fv-probe-{suffix}.webp", b"probe", "image/webp"))
        assert url.endswith(f"fv-probe-{suffix}.webp")
    finally:
        # Jangan cemari DB sesi-bersama untuk test file berikutnya.
        engine = create_engine(f"sqlite:///{db_path}", future=True)
        try:
            with Session(engine) as session:
                for row in session.scalars(
                    select(CuratedReference).where(CuratedReference.caption_text == f"fv-accept-{suffix}")
                ).all():
                    session.delete(row)
                session.commit()
        finally:
            engine.dispose()


# --------------------------------------------------------------------------- #
# Upload multi-file: sukses parsial + hasil per-file                           #
# --------------------------------------------------------------------------- #


def test_upload_multi_file_partial_success(client, admin_headers, monkeypatch, db_path):
    calls = {"count": 0}

    async def _selective_gate(image_bytes: bytes | None) -> dict:
        calls["count"] += 1
        # File pertama lolos, sisanya ditolak sudut.
        if calls["count"] == 1:
            return {
                "camera_angle": "front_straight",
                "is_front_view": True,
                "is_exhibition_booth": True,
                "viewpoint_confidence": 0.93,
                "booth_confidence": 0.93,
                "rejection_reason": None,
            }
        return {
            "camera_angle": "angled_corner",
            "is_front_view": False,
            "viewpoint_confidence": 0.91,
            "rejection_reason": "Ditolak: gambar bukan tampak depan (terdeteksi: sudut)",
        }

    monkeypatch.setattr(reference_classifier, "check_front_view", _selective_gate)

    response = client.post(
        "/api/admin/references/upload",
        data={"auto_approve": "true"},
        files=[
            ("files", ("front-ok.png", _png_bytes((10, 200, 60), variant=0), "image/png")),
            ("files", ("angled-no.png", _png_bytes((60, 10, 200), variant=1), "image/png")),
        ],
        headers=admin_headers,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    created_id = body.get("id")
    try:
        assert body["status"] in {"approved", "pending"}
        results = {item["filename"]: item for item in body["upload_results"]}
        assert results["front-ok.png"]["status"] in {"created", "duplicate"}
        assert results["angled-no.png"]["status"] == "rejected_non_front_view"
        assert "bukan tampak depan" in results["angled-no.png"]["reason"]
    finally:
        if created_id:
            engine = create_engine(f"sqlite:///{db_path}", future=True)
            try:
                with Session(engine) as session:
                    row = session.get(CuratedReference, created_id)
                    if row is not None:
                        session.delete(row)
                        session.commit()
            finally:
                engine.dispose()


def test_upload_all_non_front_view_returns_422_with_reason(client, admin_headers, monkeypatch):
    monkeypatch.setattr(reference_classifier, "check_front_view", _reject_gate("side_view"))
    response = client.post(
        "/api/admin/references/upload",
        data={"auto_approve": "true"},
        files={"file": ("side.png", _png_bytes((200, 200, 10), variant=2), "image/png")},
        headers=admin_headers,
    )
    assert response.status_code == 422, response.text
    assert "bukan tampak depan" in response.text


# --------------------------------------------------------------------------- #
# Ingest URL: penolakan tercatat sebagai rejected_non_front_view              #
# --------------------------------------------------------------------------- #


def test_ingest_url_rejected_non_front_view_records_marker(db_path, monkeypatch):
    monkeypatch.setattr(reference_classifier, "check_front_view", _reject_gate("top_down_isometric"))
    before = _reference_count(db_path)
    seen: list[dict] = []

    async def _callback(result: dict) -> None:
        seen.append(result)

    # Unduh dimock; gate menolak sebelum insert.
    import app.services.reference_harvester as harvester

    async def _safe_true(url: str) -> bool:
        return True

    class _FakeResp:
        content = _png_bytes((15, 15, 15), variant=0)

        def raise_for_status(self) -> None:
            return None

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url):
            return _FakeResp()

    monkeypatch.setattr(harvester.httpx, "AsyncClient", _FakeClient)
    monkeypatch.setattr(harvester, "is_safe_url", _safe_true)

    result = asyncio.run(
        reference_harvester.ingest_url(
            "https://example.com/booth-top.png",
            auto_approve=True,
            auto_classify=False,
            on_candidate=_callback,
        )
    )
    assert result["kind"] == "rejected_non_front_view"
    assert NON_FRONT_VIEW_LOG_PREFIX in result["error"]
    assert seen and seen[0]["kind"] == "rejected_non_front_view"
    assert _reference_count(db_path) == before


def test_harvest_keywords_scans_past_rejections_via_callback(db_path, monkeypatch):
    """Overscan: kandidat ditolak tidak menghentikan pencocokan target."""
    seen_queries: list[str] = []

    def _fake_search(keyword: str, count: int) -> list[dict]:
        seen_queries.append(keyword)
        base = "https://example.com/img"
        return [{"image": f"{base}-{i}.png"} for i in range(count)]

    monkeypatch.setattr(reference_harvester, "_search_images", _fake_search)
    calls = {"n": 0}

    async def _first_reject_then_accept(image_bytes: bytes | None) -> dict:
        calls["n"] += 1
        if calls["n"] <= 2:
            return {
                "camera_angle": "side_view",
                "is_front_view": False,
                "viewpoint_confidence": 0.9,
                "rejection_reason": "Ditolak: gambar bukan tampak depan (terdeteksi: samping)",
            }
        return {
            "camera_angle": "front_straight",
            "is_front_view": True,
            "is_exhibition_booth": True,
            "viewpoint_confidence": 0.9,
            "booth_confidence": 0.9,
            "rejection_reason": None,
        }

    monkeypatch.setattr(reference_classifier, "check_front_view", _first_reject_then_accept)

    class _FakeResp:
        def __init__(self, content: bytes):
            self.content = content

        def raise_for_status(self) -> None:
            return None

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url):
            # Bytes berbeda per hasil agar dHash tidak saling duplikat.
            return _FakeResp(_png_bytes((calls["n"], calls["n"] % 90, 70), variant=calls["n"] % 3))

    monkeypatch.setattr(reference_harvester.httpx, "AsyncClient", _FakeClient)

    events: list[dict] = []

    async def _callback(result: dict) -> None:
        events.append(result)

    created = asyncio.run(
        reference_harvester.harvest_by_keyword(
            "minimalist booth",
            1,
            auto_approve=True,
            auto_classify=False,
            on_candidate=_callback,
        )
    )
    try:
        assert seen_queries and "front view" in seen_queries[0]
        assert len(created) == 1
        kinds = [event.get("kind") for event in events]
        assert kinds.count("rejected_non_front_view") == 2
        assert kinds.count("created") == 1
    finally:
        engine = create_engine(f"sqlite:///{db_path}", future=True)
        try:
            with Session(engine) as session:
                for ref_id in created:
                    row = session.get(CuratedReference, ref_id)
                    if row is not None:
                        session.delete(row)
                session.commit()
        finally:
            engine.dispose()
