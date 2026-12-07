"""Tests untuk asset auto-categoriser (vision + fallback zero-failure).

Karena test suite memakai model sinchron (TestClient) tanpa pytest-asyncio,
setiap skenario async dijalankan lewat asyncio.run di dalam test sync.
"""
from __future__ import annotations

import asyncio
import io
import json

import pytest
from PIL import Image
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AssetCategory, CuratedReference, ReferenceCategory, ReferenceImage
from app.db.session import AsyncSessionLocal
from app.services import asset_classifier as asset_classifier_module
from app.services.asset_classifier import PLACEMENT_ZONES, classify_uploaded_asset
import app.services.reference_classifier as classifier
import app.services.reference_harvester as harvester


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (56, 189, 248)).save(buf, format="PNG")
    return buf.getvalue()


async def _seed_category(
    session: AsyncSession,
    slug: str,
    name_id: str,
    zone: str,
    keywords: str,
    dims=(60, 60, 85),
) -> AssetCategory:
    cat = await session.scalar(select(AssetCategory).where(AssetCategory.slug == slug))
    if cat is None:
        cat = AssetCategory(
            slug=slug,
            name=slug,
            name_id=name_id,
            placement_zone=zone,
            default_width_cm=dims[0],
            default_depth_cm=dims[1],
            default_height_cm=dims[2],
            keywords=keywords,
            sort_order=1,
            is_active=True,
        )
        session.add(cat)
    else:
        cat.name = slug
        cat.name_id = name_id
        cat.placement_zone = zone
        cat.default_width_cm = dims[0]
        cat.default_depth_cm = dims[1]
        cat.default_height_cm = dims[2]
        cat.keywords = keywords
        cat.sort_order = 1
        cat.is_active = True
    return cat


def _run(coro):
    return asyncio.run(coro)


def _classify(session: AsyncSession, data: bytes, name: str, hint: str | None = None):
    return classify_uploaded_asset(data, "photo.png", hint or name, session)


async def _no_vision(catalog, data_uri):
    """Stabilkan test keyword: lewati model vision."""
    return None


@pytest.fixture(autouse=True)
def _isolate_asset_categories():
    """Pastikan tiap test mulai dari state AssetCategory yang identik.

    Karena test suite memakai sinchron TestClient/asyncio.run, fixture ini
    menyimpan snapshot, kosongkan tabel, lalu memulihkan di akhir (termasuk
    bila test gagal). Ini mencegah seed antar-test saling menimpa dan
    memicu UNIQUE constraint.
    """

    async def snapshot():
        async with AsyncSessionLocal() as session:
            rows = (await session.execute(select(AssetCategory))).scalars().all()
            return [
                {c.name: getattr(row, c.name) for c in AssetCategory.__table__.columns}
                for row in rows
            ]

    async def clear():
        async with AsyncSessionLocal() as session:
            await session.execute(delete(AssetCategory))
            await session.commit()

    async def restore(rows):
        async with AsyncSessionLocal() as session:
            await session.execute(delete(AssetCategory))
            for row in rows:
                session.add(AssetCategory(**row))
            await session.commit()

    baseline = _run(snapshot())
    _run(clear())
    try:
        yield
    finally:
        _run(restore(baseline))


def test_placement_zones_valid():
    assert set(PLACEMENT_ZONES) == {
        "floor",
        "wall",
        "ceiling",
        "tabletop",
        "structural",
        "flexible",
    }


def test_keyword_fallback_picks_correct_category(monkeypatch):
    monkeypatch.setattr(asset_classifier_module, "_vision_classify", _no_vision)

    async def scenario():
        async with AsyncSessionLocal() as session:
            await _seed_category(
                session,
                "furniture_seating",
                "Furnitur & Tempat Duduk",
                "floor",
                "kursi, chair, bangku, bench, seat, sofa",
            )
            await _seed_category(
                session,
                "electronics_av",
                "Elektronik & Audio-Visual",
                "wall",
                "tv, layar, monitor, screen, speaker, audio",
            )
            await session.commit()
            result = await _classify(
                session, _png_bytes(), "kursi_meja_minimalis.png", "Kursi Kulit Kayu"
            )
            assert result["category_slug"] == "furniture_seating"
            assert result["placement_zone"] == "floor"
            assert result["source"] in {"keywords", "fallback_default"}
            assert 0.0 <= result["confidence"] <= 1.0
            assert result["estimated_width_cm"] == 60.0
            assert result["estimated_height_cm"] == 85.0

    _run(scenario())


def test_slug_hint_matches_electronics(monkeypatch):
    monkeypatch.setattr(asset_classifier_module, "_vision_classify", _no_vision)

    async def scenario():
        async with AsyncSessionLocal() as session:
            await _seed_category(
                session,
                "electronics_av",
                "Elektronik & Audio-Visual",
                "wall",
                "tv, layar, monitor, screen, speaker, audio",
            )
            await session.commit()
            result = await _classify(session, _png_bytes(), "layar_tv.jpg", "TV 55 inch")
            assert result["category_slug"] == "electronics_av"
            assert result["placement_zone"] == "wall"

    _run(scenario())


def test_vision_json_accepted(monkeypatch):
    """Bila Vision menyebut kategori/slug valid, hasil vision dipakai."""
    async def scenario():
        async with AsyncSessionLocal() as session:
            await _seed_category(
                session,
                "lighting_fixtures",
                "Pencahayaan / Lampu",
                "ceiling",
                "lampu, lamp, downlight, pendant",
            )
            await session.commit()

            import app.services.asset_classifier as ac

            async def fake_vision(catalog, data_uri):
                return {
                    "category_slug": "lighting_fixtures",
                    "placement_zone": "ceiling",
                    "suggested_name_id": "Lampu Pendant",
                    "estimated_width_cm": 40,
                    "estimated_depth_cm": 40,
                    "estimated_height_cm": 50,
                    "confidence": 0.93,
                }

            monkeypatch.setattr(ac, "_vision_classify", fake_vision)
            result = await _classify(session, _png_bytes(), "lamp.jpg", "Lampu")
            assert result["category_slug"] == "lighting_fixtures"
            assert result["placement_zone"] == "ceiling"
            assert result["source"] == "vision"
            assert result["confidence"] == 0.93
            assert result["estimated_width_cm"] == 40.0

    _run(scenario())


def test_vision_invalid_slug_falls_back(monkeypatch):
    """Vision menyebut slug yang tidak ada -> turun ke keyword, tidak raise."""
    async def scenario():
        async with AsyncSessionLocal() as session:
            await _seed_category(
                session,
                "furniture_seating",
                "Furnitur & Tempat Duduk",
                "floor",
                "kursi, chair, bangku, bench, seat, sofa",
            )
            await session.commit()

            import app.services.asset_classifier as ac

            async def fake_vision(catalog, data_uri):
                return {
                    "category_slug": "not_a_real_category",
                    "placement_zone": "bogus_zone",
                    "suggested_name_id": "Apa",
                    "confidence": 0.99,
                }

            monkeypatch.setattr(ac, "_vision_classify", fake_vision)
            result = await _classify(session, _png_bytes(), "kursi.jpg", "Kursi")
            assert result["category_slug"] == "furniture_seating"
            assert result["placement_zone"] == "floor"
            assert result["source"] != "vision"

    _run(scenario())


def test_vision_timeout_falls_back_to_keywords(monkeypatch):
    """Vision timeout/error -> keyword matching, tidak raise."""
    async def scenario():
        async with AsyncSessionLocal() as session:
            await _seed_category(
                session,
                "counters_displays",
                "Meja Layanan & Pajangan",
                "floor",
                "meja, counter, display, rak, shelf",
            )
            await session.commit()

            import app.services.asset_classifier as ac

            async def boom(catalog, data_uri):
                raise TimeoutError("vision timeout")

            monkeypatch.setattr(ac, "_vision_classify", boom)
            result = await _classify(session, _png_bytes(), "counter_meja.jpg", "Meja Counter")
            assert result["category_slug"] == "counters_displays"
            assert result["placement_zone"] == "floor"

    _run(scenario())


def test_vision_error_never_raises(monkeypatch):
    """Exception tak terduga dari Vision tetap jatuh ke fallback."""
    async def scenario():
        async with AsyncSessionLocal() as session:
            await _seed_category(
                session,
                "decor_props",
                "Dekorasi & Properti",
                "flexible",
                "dekor, properti, tanaman, hiasan",
            )
            await session.commit()

            import app.services.asset_classifier as ac

            async def boom(catalog, data_uri):
                raise RuntimeError("internal vision crash")

            monkeypatch.setattr(ac, "_vision_classify", boom)
            result = await _classify(session, _png_bytes(), "tanaman.jpg", "Tanaman")
            assert result["category_slug"] == "decor_props"
            assert result["source"] in {"keywords", "fallback_default"}

    _run(scenario())


def test_empty_db_falls_back_hardcoded():
    """Tanpa kategori di DB, tetap kembalikan hasil yang valid (tidak raise)."""
    async def scenario():
        async with AsyncSessionLocal() as session:
            await session.execute(delete(AssetCategory))
            await session.commit()
            result = await _classify(session, _png_bytes(), "x.jpg", "X")
            assert result["category_slug"] == "furniture_seating"
            assert result["placement_zone"] == "floor"
            assert result["source"] == "fallback_hardcoded"

    _run(scenario())


def test_classify_is_deterministic():
    """Dua pemanggilan identik memberi kategori/zona sama."""
    async def scenario():
        async with AsyncSessionLocal() as session:
            await _seed_category(
                session,
                "hero_products",
                "Produk Utama & Merch",
                "tabletop",
                "produk, merchandise, mug, kanvas, poster",
            )
            await session.commit()
            a = await _classify(session, _png_bytes(), "kanvas_poster.jpg", "Kanvas Produk")
            b = await _classify(session, _png_bytes(), "kanvas_poster.jpg", "Kanvas Produk")
            assert a["category_slug"] == b["category_slug"]
            assert a["placement_zone"] == b["placement_zone"]

    _run(scenario())


def test_harvester_writes_exclusively_to_curated_reference(monkeypatch):
    """Harvest menulis CuratedReference, tidak menulis ReferenceImage."""
    source = "https://example.com/phase3b_harvest.png"

    class _Resp:
        content = b"fake-image-bytes"

        def raise_for_status(self) -> None:
            pass

    class _Client:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args, **kwargs) -> bool:
            return False

        async def get(self, url: str):
            return _Resp()

    class _DDGS:
        def __enter__(self):
            return self

        def __exit__(self, *args, **kwargs) -> bool:
            return False

        def images(self, keywords, max_results=5):
            return [{"image": source}]

    async def _allow_front_view(image_bytes: bytes | None) -> dict:
        return {
            "camera_angle": "front_straight",
            "is_front_view": True,
            "is_exhibition_booth": True,
            "viewpoint_confidence": 0.95,
            "booth_confidence": 0.95,
            "rejection_reason": None,
        }

    monkeypatch.setattr(classifier, "check_front_view", _allow_front_view)
    monkeypatch.setattr(harvester, "DDGS", _DDGS)
    monkeypatch.setattr(harvester.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(
        harvester,
        "process_reference_image",
        lambda data, name: {
            "phash": "phash_phase3b_harvest",
            "local_image_url": "/media/references/phase3b_harvest.webp",
            "thumbnail_url": "/media/references/phase3b_harvest.webp",
            "width": 800,
            "height": 600,
        },
    )

    async def scenario():
        async with AsyncSessionLocal() as db:
            try:
                ids = await harvester.harvest_by_keyword("phase3b booth", 1)
                assert ids
                ref = await db.scalar(
                    select(CuratedReference).where(CuratedReference.source_url == source)
                )
                assert ref is not None
                assert ref.status == "approved"
                assert ref.phash == "phash_phase3b_harvest"
                assert json.loads(ref.category_slugs)
                legacy = await db.scalar(
                    select(ReferenceImage).where(ReferenceImage.source_url == source)
                )
                assert legacy is None
            finally:
                await db.execute(delete(CuratedReference).where(CuratedReference.source_url == source))
                await db.commit()

    _run(scenario())


def test_classifier_updates_curated_reference(monkeypatch):
    """Vision classifier menulis status/lighting/quality/blueprint ke CuratedReference."""
    import app.services.reference_classifier as classifier_module

    async def fake_gateway(**kwargs):
        return (
            '{"is_valid_booth": true, "quality_score": 8.4, '
            '"primary_style_slug": "eco_wood", "category_slugs": ["eco_wood"], '
            '"prompt_blueprint": "blueprint-123", "lighting_profile": "expo_daylight"}'
        )

    monkeypatch.setattr(classifier_module, "post_chat_completion", fake_gateway)

    async def scenario():
        async with AsyncSessionLocal() as db:
            ref = CuratedReference(
                image_url="/media/references/nope.png",
                category_slug="eco_wood",
                status="pending",
                caption_text="phase3b classifier",
                style_tags="[]",
                color_palette="[]",
                category_slugs='["eco_wood"]',
                used_for_training=False,
            )
            db.add(ref)
            await db.commit()
            await db.refresh(ref)
            try:
                result = await classifier_module.classify_reference(ref.id, db)
                assert result is not None
                assert ref.status == "approved"
                assert ref.lighting_profile == "expo_daylight"
                assert ref.quality_score == 8.4
                assert ref.prompt_blueprint == "blueprint-123"
            finally:
                await db.delete(ref)
                await db.commit()

    _run(scenario())


def test_references_filter_multi_dimension(client):
    """Filter style, structure, dan q tetap akurat pada CuratedReference."""
    async def scenario():
        async with AsyncSessionLocal() as db:
            wood = CuratedReference(
                image_url="/media/phase3b_wood.png",
                category_slug="eco_wood",
                style_tags='["natural"]',
                color_palette="[]",
                caption_text="Wooden island table",
                status="approved",
                category_slugs='["eco_wood","island"]',
                used_for_training=False,
            )
            industrial = CuratedReference(
                image_url="/media/phase3b_industrial.png",
                category_slug="industrial_raw",
                style_tags='["industrial"]',
                color_palette="[]",
                caption_text="Industrial full canopy booth",
                status="approved",
                category_slugs='["industrial_raw","full_canopy"]',
                used_for_training=False,
            )
            db.add_all([wood, industrial])
            await db.commit()
            await db.refresh(wood)
            await db.refresh(industrial)
            try:
                ids = {wood.id, industrial.id}

                resp = client.get("/api/references", params={"style": "eco_wood"})
                assert resp.status_code == 200
                got = {item["id"] for item in resp.json()["items"]}
                assert wood.id in got and industrial.id not in got

                resp = client.get("/api/references", params={"structure": "full_canopy"})
                assert resp.status_code == 200
                got = {item["id"] for item in resp.json()["items"]}
                assert industrial.id in got and wood.id not in got

                resp = client.get("/api/references", params={"q": "wooden"})
                assert resp.status_code == 200
                got = {item["id"] for item in resp.json()["items"]}
                assert wood.id in got and industrial.id not in got
            finally:
                await db.execute(delete(CuratedReference).where(CuratedReference.id.in_(ids)))
                await db.commit()

    _run(scenario())


def test_health_alias(client):
    assert client.get("/health").status_code == 200
    assert client.get("/api/health").status_code == 200