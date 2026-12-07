"""Kebijakan booth pameran: SSOT query, normalisasi, pre-filter, dual gate, stats."""
from __future__ import annotations

import asyncio
import io
import uuid

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.models import ReferenceHarvestJob
from app.services import reference_classifier, reference_harvester
from app.services.booth_policy import (
    BOOTH_EXCLUSION_GROUPS,
    BOOTH_NEGATIVE_PROMPT_FRAGMENT,
    PRECISION_STYLE_QUERIES,
    append_booth_negative,
    flattened_exclusion_phrases,
    has_booth_context,
    is_exclusion_phrase_hit,
    normalize_booth_keyword,
)
from app.services.reference_classifier import (
    NON_BOOTH_LOG_PREFIX,
    NonBoothError,
    check_front_view,
)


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


def _mock_gateway(monkeypatch, raw: str | None):
    async def _fake_post(**kwargs):
        return raw

    monkeypatch.setattr(reference_classifier, "post_chat_completion", _fake_post)
    monkeypatch.setattr(
        reference_classifier, "resolve_vision_config", lambda: ("http://gateway", None, "m", 5.0)
    )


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


def _reject_booth(camera_angle: str = "front_straight"):
    async def _gate(image_bytes: bytes | None) -> dict:
        return {
            "camera_angle": camera_angle,
            "is_front_view": camera_angle == "front_straight",
            "is_exhibition_booth": False,
            "viewpoint_confidence": 0.9,
            "booth_confidence": 0.1,
            "rejection_reason": "Ditolak: gambar bukan booth pameran",
        }

    return _gate


def _reference_count(db_path) -> int:
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    try:
        from app.db.models import CuratedReference
        with Session(engine) as session:
            return len(session.scalars(select(CuratedReference.id)).all())
    finally:
        engine.dispose()


# --------------------------------------------------------------------------- #
# SSOT: grup pengecualian, query presisi, normalisasi                          #
# --------------------------------------------------------------------------- #


def test_exclusion_groups_complete_six():
    assert set(BOOTH_EXCLUSION_GROUPS) == {
        "residential",
        "permanent_facade",
        "permanent_interior",
        "wrong_booth_homonyms",
        "non_expo_events",
        "bad_composition",
    }
    phrases = flattened_exclusion_phrases()
    assert len(phrases) >= 100
    assert "front porch" in phrases and "phone booth" in phrases
    assert "isometric view" in phrases and "living room" in phrases


def test_official_categories_not_blocked_by_single_words():
    """Kata tunggal resmi tidak boleh muncul sebagai frasa blokir mandiri."""
    for word in ("container", "cafe", "coffee", "mall", "shop", "outdoor", "wood", "car", "vehicle"):
        assert word not in flattened_exclusion_phrases()
        # Dan frasa resmi berbasis kata itu tidak terkena word-boundary.
        assert is_exclusion_phrase_hit(f"{word} exhibition booth") is None


def test_exclusion_phrase_hit_uses_word_boundary():
    assert is_exclusion_phrase_hit("Wooden house with front porch design") == "house"
    assert is_exclusion_phrase_hit("modern container exhibition booth trade show") is None
    assert is_exclusion_phrase_hit("phone booth in london") == "phone booth"
    assert is_exclusion_phrase_hit("mal kiosk pop up booth") is None
    assert is_exclusion_phrase_hit(None) is None


def test_precision_queries_nine_slugs_with_anchors():
    assert len(PRECISION_STYLE_QUERIES) == 9
    assert set(PRECISION_STYLE_QUERIES) == {
        "eco_wood", "modern_geometric", "tech_futuristic", "minimalist_scandi",
        "luxury_boutique", "industrial_raw", "playful_pop", "cultural_ethnic",
        "modular_r8",
    }
    for slug, query in PRECISION_STYLE_QUERIES.items():
        lowered = query.lower()
        assert "exhibition booth" in lowered or "trade show" in lowered, slug
        assert "front elevation view" in lowered, slug


def test_normalize_booth_keyword_appends_when_missing():
    assert normalize_booth_keyword("wood house") == "wood house exhibition booth trade show stand"
    assert normalize_booth_keyword("") == ""
    assert normalize_booth_keyword("exhibition booth") == "exhibition booth"
    assert normalize_booth_keyword("trade show display") == "trade show display"
    assert normalize_booth_keyword("expo poster") == "expo poster"


def test_enrich_search_query_idempotent_and_anchored():
    # Query presisi (sudah lengkap) tidak digandakan.
    precision = PRECISION_STYLE_QUERIES["eco_wood"]
    assert reference_harvester.enrich_search_query(precision) == precision
    # Keyword telanjang mendapat booth + front, masing-masing sekali.
    enriched = reference_harvester.enrich_search_query("industrial raw")
    assert enriched.count("exhibition booth") == 1
    assert enriched.count("front view straight on elevation") == 1
    assert reference_harvester.enrich_search_query(enriched) == enriched
    # "front elevation view" sudah di query -> suffix front tidak digandakan.
    front_only = "modern geometric corporate trade show booth stand exhibition hall front elevation view"
    assert reference_harvester.enrich_search_query(front_only) == front_only


def test_negative_fragment_dedup_idempotent():
    once = append_booth_negative("blurry, low quality")
    twice = append_booth_negative(once)
    assert once == twice
    for phrase in ("residential house", "front porch", "building facade", "phone booth", "isometric view"):
        assert phrase in once
    assert "blurry" in once


# --------------------------------------------------------------------------- #
# Dual gatekeeper                                                             #
# --------------------------------------------------------------------------- #


def test_dual_gate_accepts_front_and_booth(monkeypatch):
    import json

    _mock_gateway(
        monkeypatch,
        json.dumps(
            {
                "camera_angle": "front_straight",
                "is_front_view": True,
                "is_exhibition_booth": True,
                "viewpoint_confidence": 0.9,
                "booth_confidence": 0.93,
                "rejection_reason": None,
            }
        ),
    )
    result = asyncio.run(check_front_view(_png_bytes()))
    assert result["is_front_view"] is True
    assert result["is_exhibition_booth"] is True
    assert result["rejection_reason"] is None


def test_dual_gate_rejects_front_view_house(monkeypatch):
    """Foto rumah tampak depan: sudut lolos tetapi non-booth ditolak."""
    import json

    _mock_gateway(
        monkeypatch,
        json.dumps(
            {
                "camera_angle": "front_straight",
                "is_front_view": True,
                "is_exhibition_booth": False,
                "viewpoint_confidence": 0.91,
                "booth_confidence": 0.08,
                "rejection_reason": "foto rumah tinggal",
            }
        ),
    )
    result = asyncio.run(check_front_view(_png_bytes()))
    assert result["is_front_view"] is True
    assert result["is_exhibition_booth"] is False
    assert "bukan booth pameran" in result["rejection_reason"]


def test_dual_gate_rejects_angle_before_booth(monkeypatch):
    import json

    _mock_gateway(
        monkeypatch,
        json.dumps(
            {
                "camera_angle": "side_view",
                "is_front_view": False,
                "is_exhibition_booth": True,
                "viewpoint_confidence": 0.9,
                "booth_confidence": 0.9,
                "rejection_reason": None,
            }
        ),
    )
    result = asyncio.run(check_front_view(_png_bytes()))
    assert result["is_front_view"] is False
    assert "bukan tampak depan" in result["rejection_reason"]


def test_store_reference_raises_non_booth_without_insert(db_path, monkeypatch):
    monkeypatch.setattr(reference_classifier, "check_front_view", _reject_booth())
    before = _reference_count(db_path)
    with pytest.raises(NonBoothError):
        asyncio.run(
            reference_harvester._store_reference(
                data=_png_bytes(variant=2),
                filename="house.png",
                source_url=None,
                caption="house",
                auto_approve=True,
                auto_classify=False,
            )
        )
    assert _reference_count(db_path) == before


def test_prefilter_rejects_house_metadata_without_download(db_path, monkeypatch):
    """Kandidat dengan judul 'front porch...' ditolak sebelum unduh."""
    downloads = {"count": 0}

    def _fake_search(keyword: str, count: int) -> list[dict]:
        return [
            {"image": "https://example.com/house.jpg", "title": "Wooden house with front porch"},
            {"image": "https://example.com/booth.jpg", "title": "modern container exhibition booth"},
        ]

    monkeypatch.setattr(reference_harvester, "_search_images", _fake_search)
    monkeypatch.setattr(reference_classifier, "check_front_view", _allow_front_view())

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
            downloads["count"] += 1
            return _FakeResp(_png_bytes((downloads["count"], 50, 70), variant=downloads["count"] % 3))

    monkeypatch.setattr(reference_harvester.httpx, "AsyncClient", _FakeClient)
    events: list[dict] = []

    async def _callback(result: dict) -> None:
        events.append(result)

    created = asyncio.run(
        reference_harvester.harvest_by_keyword(
            "wood", 1, auto_approve=True, auto_classify=False, on_candidate=_callback
        )
    )
    try:
        kinds = [event.get("kind") for event in events]
        assert kinds[0] == "rejected_non_booth"
        assert NON_BOOTH_LOG_PREFIX in (events[0].get("error") or "")
        assert len(created) == 1
        assert downloads["count"] == 1  # kandidat rumah tidak pernah diunduh
    finally:
        engine = create_engine(f"sqlite:///{db_path}", future=True)
        try:
            from app.db.models import CuratedReference

            with Session(engine) as session:
                for ref_id in created:
                    row = session.get(CuratedReference, ref_id)
                    if row is not None:
                        session.delete(row)
                session.commit()
        finally:
            engine.dispose()


def test_upload_rejects_non_booth_image_422(client, admin_headers, monkeypatch):
    monkeypatch.setattr(reference_classifier, "check_front_view", _reject_booth())
    response = client.post(
        "/api/admin/references/upload",
        data={"auto_approve": "true"},
        files={"file": ("facade.png", _png_bytes((200, 200, 10), variant=2), "image/png")},
        headers=admin_headers,
    )
    assert response.status_code == 422, response.text
    assert "bukan booth pameran" in response.text


def test_job_dict_exposes_non_booth_count(client, admin_headers, monkeypatch):
    from app.db.models import ReferenceHarvestJob as Job

    suffix = uuid.uuid4().hex[:8]

    # Masukkan job dengan log non-booth via sesi async test DB.
    async def _seed() -> None:
        from app.db.session import AsyncSessionLocal

        async with AsyncSessionLocal() as db:
            db.add(
                Job(
                    id=f"job-nb-{suffix}",
                    type="keyword",
                    status="failed",
                    error_log=f"{NON_BOOTH_LOG_PREFIX} Ditolak: bukan booth\n- {NON_BOOTH_LOG_PREFIX} lagi",
                )
            )
            db.add(Job(id=f"job-nb-act-{suffix}", type="keyword", status="running"))
            await db.commit()

    asyncio.run(_seed())
    try:
        jobs = client.get("/api/admin/references/harvest-jobs", headers=admin_headers).json()
        mine = [j for j in jobs if j["id"] == f"job-nb-{suffix}"]
        assert mine and mine[0]["rejected_non_booth"] == 2
    finally:
        async def _cleanup() -> None:
            from app.db.session import AsyncSessionLocal

            async with AsyncSessionLocal() as db:
                for job_id in (f"job-nb-{suffix}", f"job-nb-act-{suffix}"):
                    row = await db.get(Job, job_id)
                    if row is not None:
                        await db.delete(row)
                await db.commit()

        asyncio.run(_cleanup())


def test_spatial_finish_directive_anchors_booth():
    from app.services.spatial_prompt_compiler import FINISH_DIRECTIVE

    lowered = FINISH_DIRECTIVE.lower()
    assert "exhibition booth / trade show stand" in lowered
    assert "residential houses" in lowered
    assert "phone/diner/toll booth" in lowered
    assert "isometric/floorplan" in lowered


def test_mock_enhancer_negative_contains_booth_fragment():
    from app.services.ai_enhancer import MockPromptEnhancer

    result = asyncio.run(MockPromptEnhancer().enhance("booth test"))
    assert "residential house" in result.negative_prompt
    assert "phone booth" in result.negative_prompt
