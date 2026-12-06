"""Tahap 4B-FINAL: test suite Spatial Prompt Compiler + integrasi route/render.

Cakupan:
  * 6 placement_zone fisik (floor/wall/ceiling/tabletop/structural/flexible) dengan
    koordinat & dimensi kanvas/nilai.
  * prompt_blueprint + injeksi taksonomi DB 5 dimensi + Brand-Clean Invariant
    (termasuk kategori style eksklusif DB, membuktikan tanpa daftar style hardcode).
  * 4 lighting preset + translasi slider intensity/warmth/ambience.
  * batas threshold strict_preservation (75 vs 74, 40 vs 39) dan
    normalize_preservation (0.85 -> 85, clamping, fallback).
  * pelestarian prompt user + state kosong graceful (tanpa referensi, referensi
    legacy tanpa blueprint, 0 placement, refined == subject, kategori tak dikenal)
    + determinisme urutan.
  * integrasi endpoint /ai/enhance-prompt (termasuk merge guard route-level
    dengan stub enhancer yang menghapus konteks) dan /projects/{id}/render
    (compiled prompt disimpan di prompt_hermes_enhanced, legacy 0.85,
    proyek kosong, provider ditiru/mock).
"""
from __future__ import annotations

import asyncio
import io
import json
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.models import (
    AssetCategory,
    CanvasPlacement,
    CuratedReference,
    Project,
    ReferenceCategory,
    UserAsset,
)
from app.services.ai_enhancer import EnhanceResult, merge_enhanced_prompt
from app.services.spatial_prompt_compiler import (
    BRAND_CLEAN_INVARIANT,
    compile_spatial_prompt,
    normalize_preservation,
)
from app.api.routes import ai as ai_routes

USER_EMAIL = "user@booth.ai"
USER_PASSWORD = "demo-password"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_png(width: int = 64, height: int = 48, color=(20, 30, 60, 255)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _run_async(db_path: Path, factory):
    """Jalankan coroutine dengan engine SQLite terisolasi per test (aman lintas loop)."""

    async def _runner():
        engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", future=True)
        session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with session_factory() as db:
            result = await factory(db)
        await engine.dispose()
        return result

    return asyncio.run(_runner())


async def _user_id(db: AsyncSession) -> str:
    from sqlalchemy import select

    from app.db.models import User

    user = await db.scalar(select(User).where(User.email == USER_EMAIL))
    assert user is not None, "fixture conftest belum membuat user demo"
    return user.id


async def _project(
    db: AsyncSession, user_id: str, *, reference_id: str | None = None, **overrides
) -> Project:
    overrides.setdefault("title", "Booth Compiler Test")
    project = Project(user_id=user_id, reference_id=reference_id, **overrides)
    db.add(project)
    await db.flush()
    return project


_TOKEN = [0]


def _token() -> str:
    """Slug unik per test (DB diuji dibagi antar-test)."""
    _TOKEN[0] += 1
    return f"t{_TOKEN[0]:04d}"


async def _asset_category(
    db: AsyncSession,
    *,
    slug: str,
    zone: str,
    name: str | None = None,
    dw: int = 100,
    dd: int = 60,
    dh: int = 100,
) -> AssetCategory:
    category = AssetCategory(
        slug=f"{slug}_{_token()}",
        name=name or slug,
        name_id=name or slug,
        placement_zone=zone,
        default_width_cm=dw,
        default_depth_cm=dd,
        default_height_cm=dh,
    )
    db.add(category)
    await db.flush()
    return category


async def _ref_category(
    db: AsyncSession,
    *,
    slug: str,
    dimension: str,
    name: str | None = None,
    description: str | None = None,
) -> ReferenceCategory:
    category = ReferenceCategory(
        slug=f"{slug}_{_token()}",
        name=name or slug,
        name_id=name or slug,
        dimension=dimension,
        description=description,
    )
    db.add(category)
    await db.flush()
    return category


async def _asset(
    db: AsyncSession,
    user_id: str,
    *,
    name: str,
    category_slug: str,
    zone: str | None,
    dims: tuple[float, float, float] = (40, 80, 75),
) -> UserAsset:
    asset = UserAsset(
        user_id=user_id,
        name=name,
        category=category_slug,
        category_slug=category_slug,
        placement_zone=zone,
        original_url=f"/media/{name}.png",
        nobg_png_url=f"/media/{name}.png",
        dim_length_cm=dims[0],
        dim_width_cm=dims[1],
        dim_height_cm=dims[2],
    )
    db.add(asset)
    await db.flush()
    return asset


async def _placement(
    db: AsyncSession,
    project_id: str,
    asset: UserAsset,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    z: int = 1,
    rotation: float = 0.0,
    flip_x: bool = False,
) -> CanvasPlacement:
    placement = CanvasPlacement(
        project_id=project_id,
        asset_id=asset.id,
        pos_x_px=x,
        pos_y_px=y,
        width_px=w,
        height_px=h,
        scale_ratio=1.0,
        rotation_deg=rotation,
        z_index=z,
        flip_x=flip_x,
    )
    db.add(placement)
    await db.flush()
    return placement


async def _reference(
    db: AsyncSession,
    *,
    id: str = "ref-test",
    category_slug: str = "style_base",
    category_slugs: list[str] | None = None,
    prompt_blueprint: str | None = "BLUEPRINT_MARKER",
    lighting_profile: str | None = "expo_daylight",
    caption_text: str = "Referensi uji compiler",
    image_url: str = "/media/refs/ref-test.png",
    status: str = "approved",
) -> CuratedReference:
    reference = CuratedReference(
        id=id,
        image_url=image_url,
        thumbnail_url=image_url,
        category_slug=category_slug,
        caption_text=caption_text,
        status=status,
        prompt_blueprint=prompt_blueprint,
        lighting_profile=lighting_profile,
        category_slugs=json.dumps(category_slugs) if category_slugs else None,
    )
    db.add(reference)
    await db.flush()
    return reference


# ---------------------------------------------------------------------------
# 1. Enam placement_zone fisik — koordinat & dimensi
# ---------------------------------------------------------------------------

ZONE_CASES = [
    (
        "floor",
        "asset_floor",
        "cat_floor",
        "Grounded firmly on the booth flooring",
        40.0,
        120.0,
        220.0,
        160.0,
        (50, 90, 120),
    ),
    (
        "wall",
        "asset_wall",
        "cat_wall",
        "Mounted flush against the booth backdrop",
        300.0,
        40.0,
        180.0,
        240.0,
        (60, 100, 140),
    ),
    (
        "ceiling",
        "asset_ceiling",
        "cat_ceiling",
        "Suspended securely from the overhead canopy",
        520.0,
        200.0,
        160.0,
        120.0,
        (70, 110, 160),
    ),
    (
        "tabletop",
        "asset_tabletop",
        "cat_tabletop",
        "Resting stably on top of a display counter",
        140.0,
        380.0,
        200.0,
        100.0,
        (80, 120, 180),
    ),
    (
        "structural",
        "asset_structural",
        "cat_structural",
        "Integrated as primary booth architecture",
        620.0,
        60.0,
        240.0,
        200.0,
        (90, 140, 200),
    ),
    (
        "flexible",
        "asset_flexible",
        "cat_flexible",
        "Positioned naturally per the canvas layout",
        420.0,
        420.0,
        120.0,
        180.0,
        (100, 160, 220),
    ),
]


@pytest.mark.parametrize(
    "zone,asset_slug,category_slug,directive, x,y,w,h,dims",
    ZONE_CASES,
    ids=[case[0] for case in ZONE_CASES],
)
def test_placement_zone_directive_coordinates_and_dimensions(
    db_path,
    zone,
    asset_slug,
    category_slug,
    directive,
    x,
    y,
    w,
    h,
    dims,
):
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        category = await _asset_category(db, slug=category_slug, zone=zone, name=f"Category {zone}")
        asset = await _asset(
            db,
            user_id,
            name=asset_slug,
            category_slug=category.slug,
            zone=zone,
            dims=dims,
        )
        project = await _project(db, user_id)
        await _placement(db, project.id, asset, x, y, w, h, z=2)
        await db.commit()

        result = await compile_spatial_prompt(db, project.id, user_prompt="booth uji zone")

        assert result.placement_count == 1
        assert result.zones_used == (zone,)
        item = result.manifest[0]
        assert item["placement_zone"] == zone
        assert item["category_slug"] == category.slug
        assert item["dimensions_cm"] == {
            "length": dims[0],
            "width": dims[1],
            "height": dims[2],
        }
        assert item["canvas"] == {
            "x": x,
            "y": y,
            "width": w,
            "height": h,
            "rotation_deg": 0.0,
            "z_index": 2,
            "flip_x": False,
            "x_ratio": round((x + w / 2) / 1024, 4),
            "y_ratio": round((y + h / 2) / 768, 4),
        }
        assert directive in result.prompt
        assert f'"{asset_slug}" [{category.slug} · {zone}]' in result.prompt
        assert f"{dims[0]:g} x {dims[1]:g} x {dims[2]:g} cm (L x W x H)" in result.prompt
        assert f"canvas x {x:g}..{x + w:g}, y {y:g}..{y + h:g} px" in result.prompt

    _run_async(db_path, _main)


def test_all_six_zones_share_one_manifest_and_are_summarized(db_path):
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        assets: dict[str, UserAsset] = {}
        project = await _project(db, user_id)
        for index, case in enumerate(ZONE_CASES):
            zone, asset_slug, category_slug, _directive, x, y, w, h, dims = case
            category = await _asset_category(
                db, slug=category_slug, zone=zone, name=f"Category {zone}"
            )
            assets[zone] = await _asset(
                db,
                user_id,
                name=asset_slug,
                category_slug=category.slug,
                zone=zone,
                dims=dims,
            )
            await _placement(db, project.id, assets[zone], x, y, w, h, z=index + 1)
        await db.commit()

        result = await compile_spatial_prompt(db, project.id, user_prompt="booth enam zona")

        assert result.placement_count == 6
        assert result.asset_count == 6
        assert set(result.zones_used) == {case[0] for case in ZONE_CASES}
        assert len(result.manifest) == 6
        # urutan deterministik: z_index naik
        assert [item["canvas"]["z_index"] for item in result.manifest] == [1, 2, 3, 4, 5, 6]
        for index, case in enumerate(ZONE_CASES):
            zone, asset_slug, category_slug, directive, x, y, w, h, _dims = case
            assert directive in result.prompt
            assert f'"{asset_slug}"' in result.prompt
            assert f"· {zone}]" in result.prompt

    _run_async(db_path, _main)


# ---------------------------------------------------------------------------
# 2. prompt_blueprint + taksonomi 5 dimensi + Brand-Clean Invariant
# ---------------------------------------------------------------------------


def test_blueprint_and_five_dimension_taxonomy_injection(db_path):
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        taxonomy = [
            ("style_modern", "style", "Modern Minimal", "Daya tarik bersih dan kosong"),
            ("layout_grid", "layout", "Grid Layout", "Pola grid simetris"),
            ("structure_slate", "structure", "Slate Structure", "Kerangka batu apung"),
            ("industry_showroom", "industry", "Showroom Industri", "Lingkat pabrik"),
            ("size_large", "size", "Large Scale", "Skala besar"),
        ]
        created = [
            await _ref_category(
                db, slug=slug, dimension=dimension, name=name, description=description
            )
            for slug, dimension, name, description in taxonomy
        ]
        reference = await _reference(
            db,
            id="ref-tax",
            category_slug=created[0].slug,
            category_slugs=[c.slug for c in created],
            prompt_blueprint="BLUEPRINT_MARKER\nbaris kedua blueprint",
            caption_text="Referensi taksonomi",
        )
        project = await _project(db, user_id, reference_id=reference.id)
        await db.commit()

        result = await compile_spatial_prompt(
            db, project.id, user_prompt="booth taksonomi"
        )

        assert result.blueprint_applied is True
        assert "BLUEPRINT_MARKER" in result.prompt
        assert "baris kedua blueprint" in result.prompt
        assert "- Style DNA (prompt_blueprint):" in result.prompt
        # Injeksi 5 dimensi via DB (bukan hardcode)
        for _slug, dimension, name, description in taxonomy:
            label = {
                "style": "Style",
                "layout": "Layout",
                "structure": "Structure",
                "industry": "Industry",
                "size": "Size",
            }[dimension]
            assert f"- {label}: {name} — {description}" in result.prompt
        # Urutan dimensi mengikuti DIMENSION_ORDER
        positions = [
            result.prompt.index(f"- {label}:")
            for label in ("Style", "Layout", "Structure", "Industry", "Size")
        ]
        assert positions == sorted(positions)
        # Brand-Clean Invariant eksak
        assert BRAND_CLEAN_INVARIANT in result.prompt
        assert "NEVER copy third-party logos" in result.prompt

    _run_async(db_path, _main)


def test_custom_db_only_style_category_is_used_without_hardcoded_style_list(db_path):
    """Kategori style eksklusif yang hanya ada di DB harus muncul di prompt."""
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        category = await _ref_category(
            db,
            slug="custom_aurora",
            dimension="style",
            name="Aurora Glass",
            description="Serat kaca berkilau dengan aksen merah muda",
        )
        reference = await _reference(
            db,
            id="ref-custom",
            category_slug=category.slug,
            category_slugs=[category.slug],
            prompt_blueprint=None,
            caption_text="Referensi kustom",
        )
        project = await _project(db, user_id, reference_id=reference.id)
        await db.commit()

        result = await compile_spatial_prompt(db, project.id, user_prompt="booth kustom")

        assert "Aurora Glass" in result.prompt
        assert "Serat kaca berkilau dengan aksen merah muda" in result.prompt
        assert "- Style: Aurora Glass" in result.prompt
        assert result.blueprint_applied is False
        assert "not available for this legacy reference" in result.prompt
        assert "REFERENCE STYLE DNA" in result.prompt

    _run_async(db_path, _main)


def test_brand_clean_invariant_present_when_reference_applied(db_path):
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        category = await _ref_category(
            db, slug="style_inv", dimension="style", name="Style Invariant"
        )
        reference = await _reference(
            db,
            id="ref-invariant",
            category_slug=category.slug,
            category_slugs=[category.slug],
            prompt_blueprint="BLUEPRINT_INVARIANT",
        )
        project = await _project(db, user_id, reference_id=reference.id)
        await db.commit()

        result = await compile_spatial_prompt(db, project.id, user_prompt="booth invariant")

        assert result.reference_applied is True
        assert BRAND_CLEAN_INVARIANT in result.context_block
        assert BRAND_CLEAN_INVARIANT in result.prompt

    _run_async(db_path, _main)


# ---------------------------------------------------------------------------
# 3. Empat lighting preset + translasi slider
# ---------------------------------------------------------------------------

LIGHTING_CASES = [
    (
        "expo_daylight",
        "neutral expo daylight",
        5600,
        4500,
    ),
    (
        "warm_boutique",
        "warm boutique ambience",
        3200,
        2200,
    ),
    (
        "dramatic_spotlight",
        "high-contrast dramatic spotlight",
        4300,
        2200,
    ),
    (
        "neon_futuristic",
        "neon futuristic lighting",
        6500,
        3000,
    ),
]


@pytest.mark.parametrize(
    "preset,cue,temp_cool,temp_warm",
    LIGHTING_CASES,
    ids=[case[0] for case in LIGHTING_CASES],
)
def test_lighting_preset_and_slider_translation(
    db_path, preset, cue, temp_cool, temp_warm
):
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        project = await _project(db, user_id, lighting_preset=preset)
        await db.commit()

        cool = await compile_spatial_prompt(
            db,
            project.id,
            lighting_preset=preset,
            lighting_intensity=0.25,
            lighting_warmth=0.0,
            lighting_ambience=0.9,
            user_prompt="booth pencahayaan",
        )
        warm = await compile_spatial_prompt(
            db,
            project.id,
            lighting_preset=preset,
            lighting_intensity=0.9,
            lighting_warmth=1.0,
            lighting_ambience=0.1,
            user_prompt="booth pencahayaan",
        )

        assert f"- Preset: {preset}" in cool.prompt
        assert cue in cool.prompt
        # intensity 0.25 -> 25/100 dan catatan rendah
        assert "- Intensity: 25/100 — low, heavily diffused ambient light" in cool.prompt
        # ambience 0.9 -> 90% fill, soft
        assert (
            "- Ambience: 90/100 — 90% ambient fill, soft and low-contrast shadows"
            in cool.prompt
        )
        if preset == "neon_futuristic":
            # preset neon memakai base 6500K + aksen, bukan lini K linier
            assert "6500K cyber base" in cool.prompt
        else:
            # warmth 0 -> suhu cool
            assert f"- Color temperature: {temp_cool}K (warmth 0/100)" in cool.prompt

        assert "- Intensity: 90/100 — strong key light with a clear focal pool" in warm.prompt
        assert (
            "- Ambience: 10/100 — 10% ambient fill, deeper shadows and more contrast"
            in warm.prompt
        )
        if preset == "neon_futuristic":
            assert "6500K cyber base" in warm.prompt
        else:
            assert f"- Color temperature: {temp_warm}K (warmth 100/100)" in warm.prompt

        if preset == "neon_futuristic":
            assert "6500K cyber base" in cool.prompt
            assert "Neon accent intensity: 90% with cyan/magenta edge glow" in cool.prompt
        else:
            assert "Neon accent intensity" not in cool.prompt

    _run_async(db_path, _main)


def test_lighting_clamped_and_custom_preset_fallback(db_path):
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        project = await _project(db, user_id)
        await db.commit()

        result = await compile_spatial_prompt(
            db,
            project.id,
            lighting_preset="expo_daylight",
            lighting_intensity=42.0,  # di atas 1 -> di-clamp ke 1.0
            lighting_warmth=-5.0,  # di bawah 0 -> 0
            lighting_ambience=99.0,  # di atas 1 -> 100
            user_prompt="booth clamp",
        )

        assert "- Intensity: 100/100" in result.prompt
        assert "- Color temperature: 5600K (warmth 0/100)" in result.prompt
        assert (
            "- Ambience: 100/100 — 100% ambient fill, soft and low-contrast shadows"
            in result.prompt
        )
        assert result.compiled_summary["lighting"] == {
            "preset": "expo_daylight",
            "intensity": 1.0,
            "warmth": 0.0,
            "ambience": 1.0,
        }

        custom = await compile_spatial_prompt(
            db,
            project.id,
            lighting_preset="preset_bentukan_db",
            lighting_intensity=0.5,
            lighting_warmth=0.5,
            lighting_ambience=0.5,
            user_prompt="booth preset custom",
        )
        assert "- Preset: preset_bentukan_db" in custom.prompt
        assert "custom lighting preset 'preset_bentukan_db'" in custom.prompt

    _run_async(db_path, _main)


# ---------------------------------------------------------------------------
# 4. strict_preservation: threshold + normalize
# ---------------------------------------------------------------------------


def test_strict_preservation_threshold_boundaries(db_path):
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        project = await _project(db, user_id)
        await db.commit()

        async def compile_with(value):
            return await compile_spatial_prompt(
                db, project.id, strict_preservation=value, user_prompt="booth strict"
            )

        at_75 = await compile_with(75)
        assert "STRICT — lock the exact item silhouette" in at_75.prompt
        assert "- Level: 75/100" in at_75.prompt

        below_75 = await compile_with(74)
        assert "STRICT — lock" not in below_75.prompt
        assert "MODERATE — keep every placed item recognizable" in below_75.prompt
        assert "- Level: 74/100" in below_75.prompt

        at_40 = await compile_with(40)
        assert "MODERATE — keep every placed item recognizable" in at_40.prompt
        assert "LOOSE —" not in at_40.prompt
        assert "- Level: 40/100" in at_40.prompt

        below_40 = await compile_with(39)
        assert "LOOSE — favor natural perspective" in below_40.prompt
        assert "- Level: 39/100" in below_40.prompt

        assert at_75.compiled_summary["strict_preservation"] == 75
        assert below_40.compiled_summary["strict_preservation"] == 39

    _run_async(db_path, _main)


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, 85),
        (0.85, 85),
        (0.5, 50),
        (1.0, 100),  # batas fraksi: 1.0 dianggap 100%, bukan 1%
        (0.0, 0),
        (85, 85),
        (74.6, 75),
        (-10, 0),
        (1000, 100),
        (0.001, 0),  # 0.1% -> dibulatkan 0
        ("0.5", 50),
        ("85", 85),
        ("abc", 85),  # tidak parsable -> default
        (float("nan"), 85),
        (float("inf"), 85),
    ],
)
def test_normalize_preservation(value, expected):
    assert normalize_preservation(value) == expected


def test_normalize_preservation_custom_default_and_clamp_edges():
    assert normalize_preservation(None, default=85) == 85
    assert normalize_preservation(None, default=0) == 0
    assert normalize_preservation(-5, default=50) == 0
    assert normalize_preservation(120, default=50) == 100
    assert normalize_preservation(0.999) == 100
    assert normalize_preservation(0.001) == 0


# ---------------------------------------------------------------------------
# 5. Pelestarian prompt user + state kosong graceful + determinisme
# ---------------------------------------------------------------------------


def test_user_prompt_preserved_and_refined_equal_subject_omitted(db_path):
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        project = await _project(db, user_id)
        await db.commit()

        result = await compile_spatial_prompt(
            db,
            project.id,
            user_prompt="  Booth neon dengan rak kayu  ",
            client_refined_prompt="  Booth neon dengan rak kayu  ",
        )

        assert result.refined_prompt is None
        assert result.compiled_summary["refined_prompt_included"] is False
        assert result.prompt.count("CLIENT SUBJECT (preserve verbatim):") == 1
        assert "Booth neon dengan rak kayu" in result.prompt
        # teks klien tetap verbatim di blok subjek
        assert "CLIENT SUBJECT (preserve verbatim):\nBooth neon dengan rak kayu" in result.prompt

    _run_async(db_path, _main)


def test_refined_prompt_added_only_when_different(db_path):
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        project = await _project(db, user_id)
        await db.commit()

        result = await compile_spatial_prompt(
            db,
            project.id,
            user_prompt="Subject asli",
            client_refined_prompt="Subjek asli plus arah tambahan",
        )

        assert result.refined_prompt == "Subjek asli plus arah tambahan"
        assert result.compiled_summary["refined_prompt_included"] is True
        assert "CLIENT REFINED DIRECTION (preserve verbatim):" in result.prompt
        assert "Subjek asli plus arah tambahan" in result.prompt
        assert result.prompt.count("CLIENT SUBJECT (preserve verbatim):") == 1
        assert result.prompt.count("CLIENT REFINED DIRECTION (preserve verbatim):") == 1

    _run_async(db_path, _main)


def test_empty_user_prompt_falls_back_to_project_title(db_path):
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        project = await _project(db, user_id, title="Judul Proyek Fallback")
        await db.commit()

        result = await compile_spatial_prompt(db, project.id, user_prompt="   ")

        assert result.user_prompt == "Judul Proyek Fallback"
        assert result.compiled_summary["user_prompt"] == "Judul Proyek Fallback"

    _run_async(db_path, _main)


def test_graceful_without_reference_and_without_placements(db_path):
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        project = await _project(db, user_id, lighting_preset="warm_gallery")
        await db.commit()

        result = await compile_spatial_prompt(db, project.id, user_prompt="booth kosong")

        assert result.reference_applied is False
        assert result.reference_id is None
        assert result.blueprint_applied is False
        assert result.placement_count == 0
        assert result.asset_count == 0
        assert result.zones_used == ()
        assert "REFERENCE STYLE DNA" not in result.prompt
        assert "No assets are placed on the 2D canvas" in result.prompt
        assert "do not invent placed items" in result.prompt
        # fallback lighting dari project: warm_gallery, intensity/warmth/ambience default
        assert result.compiled_summary["lighting"] == {
            "preset": "warm_gallery",
            "intensity": 1.0,
            "warmth": 0.5,
            "ambience": 0.5,
        }
        # tetap menyertakan subjek, lighting, dan invariant
        assert "booth kosong" in result.prompt
        assert "warm_gallery" in result.prompt
        assert result.compiled_summary["warnings"]  # warning transparent untuk state kosong

    _run_async(db_path, _main)


def test_legacy_reference_without_blueprint_still_applies_taxonomy(db_path):
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        category = await _ref_category(
            db, slug="legacy_style", dimension="style", name="Legacy Style", description="Gaya lama"
        )
        reference = await _reference(
            db,
            id="ref-legacy",
            category_slug=category.slug,
            category_slugs=[category.slug],
            prompt_blueprint=None,
            caption_text="Referensi legacy",
        )
        project = await _project(db, user_id, reference_id=reference.id)
        await db.commit()

        result = await compile_spatial_prompt(db, project.id, user_prompt="booth legacy")

        assert result.reference_applied is True
        assert result.blueprint_applied is False
        assert "Legacy Style" in result.prompt
        assert "not available for this legacy reference" in result.prompt
        assert BRAND_CLEAN_INVARIANT in result.prompt

    _run_async(db_path, _main)


def test_unknown_category_falls_back_gracefully(db_path):
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        # Tidak ada AssetCategory untuk slug ini -> fallback dari asset + flexible
        orphan = await _asset(
            db,
            user_id,
            name="Orphan Asset",
            category_slug="ghost_category",
            zone=None,
            dims=(33, 44, 55),
        )
        # Kategori tak dikenal tetapi asset punya placement_zone eksplisit
        walled = await _asset(
            db,
            user_id,
            name="Walled Orphan",
            category_slug="ghost_category_2",
            zone="wall",
            dims=(10, 20, 30),
        )
        project = await _project(db, user_id)
        await _placement(db, project.id, orphan, 10, 10, 100, 100, z=1)
        await _placement(db, project.id, walled, 200, 200, 120, 90, z=2)
        await db.commit()

        result = await compile_spatial_prompt(db, project.id, user_prompt="booth kategori tak dikenal")

        assert result.placement_count == 2
        by_name = {item["name"]: item for item in result.manifest}
        assert by_name["Orphan Asset"]["category_slug"] == "ghost_category"
        assert by_name["Orphan Asset"]["placement_zone"] == "flexible"
        assert by_name["Walled Orphan"]["category_slug"] == "ghost_category_2"
        assert by_name["Walled Orphan"]["placement_zone"] == "wall"
        assert "[ghost_category · flexible]" in result.prompt
        assert "[ghost_category_2 · wall]" in result.prompt
        assert "Positioned naturally per the canvas layout" in result.prompt

    _run_async(db_path, _main)


def test_compilation_is_deterministic_ordering_and_stable(db_path):
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        project = await _project(db, user_id)
        # Sama z, nama berbeda -> urutan abjad; z berbeda -> z lebih kecil dulu
        zebra = await _asset(db, user_id, name="Zebra Chair", category_slug="chair", zone="floor")
        alpha = await _asset(db, user_id, name="Alpha Table", category_slug="table", zone="floor")
        await _asset_category(db, slug="chair", zone="floor", name="Kursi")
        await _asset_category(db, slug="table", zone="floor", name="Meja")
        await db.commit()

        await _placement(db, project.id, zebra, 300, 100, 200, 200, z=1)
        await _placement(db, project.id, alpha, 100, 100, 200, 200, z=1)
        await _placement(db, project.id, alpha, 500, 100, 200, 200, z=0)
        await db.commit()

        first = await compile_spatial_prompt(db, project.id, user_prompt="booth deterministik")
        second = await compile_spatial_prompt(db, project.id, user_prompt="booth deterministik")

        # z=0 Alpha, lalu z=1: Alpha (abjad) sebelum Zebra
        assert [item["name"] for item in second.manifest] == [
            "Alpha Table",
            "Alpha Table",
            "Zebra Chair",
        ]
        assert first.prompt == second.prompt
        assert first.manifest == second.manifest
        # ulang compilasi -> identik (deterministik)
        third = await compile_spatial_prompt(db, project.id, user_prompt="booth deterministik")
        assert third.prompt == second.prompt
        assert third.manifest == second.manifest

    _run_async(db_path, _main)


# ---------------------------------------------------------------------------
# 6. Integrasi endpoint /ai/enhance-prompt
# ---------------------------------------------------------------------------


def _seed_enhance_scene(db_path: Path) -> tuple[str, str]:
    """Seed proyek + referensi + satu pemasangan floor. Return (project_id, asset_category_slug)."""

    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        ref_category = await _ref_category(
            db, slug="style_ender", dimension="style", name="Style Ender"
        )
        reference = await _reference(
            db,
            id=f"ref-ender-{_token()}",
            category_slug=ref_category.slug,
            category_slugs=[ref_category.slug],
            prompt_blueprint="BLUEPRINT_ENDER_MARKER",
            caption_text="Referensi ender",
        )
        asset_category = await _asset_category(
            db, slug="ender_floor", zone="floor", name="Lantai Ender"
        )
        asset = await _asset(
            db,
            user_id,
            name="Meja Ender",
            category_slug=asset_category.slug,
            zone="floor",
            dims=(45, 95, 110),
        )
        project = await _project(
            db, user_id, reference_id=reference.id, lighting_preset="expo_daylight"
        )
        await _placement(db, project.id, asset, 80, 160, 240, 180, z=3)
        await db.commit()
        return project.id, asset_category.slug

    return _run_async(db_path, _main)


def test_enhance_endpoint_returns_compiler_metadata_and_full_prompt(client, auth_headers, db_path):
    project_id, asset_category_slug = _seed_enhance_scene(db_path)

    res = client.post(
        "/api/ai/enhance-prompt",
        json={
            "project_id": project_id,
            "prompt_raw": "meja kayu dengan decor bunga",
            "lighting_preset": "expo_daylight",
            "lighting_intensity": 0.8,
            "lighting_warmth": 0.4,
            "lighting_ambience": 0.6,
            "strict_preservation": 85,
        },
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["mode"] == "mock"
    assert data["compiled_summary"] is not None
    assert data["reference_applied"] is True
    assert data["zones_used"] == ["floor"]
    assert data["compiled_summary"]["strict_preservation"] == 85
    assert data["compiled_summary"]["placement_count"] == 1
    assert data["compiled_summary"]["lighting"]["intensity"] == 0.8

    prompt = data["prompt_enhanced"]
    assert "meja kayu dengan decor bunga" in prompt
    assert "Meja Ender" in prompt
    assert f"{asset_category_slug} · floor" in prompt
    assert "BLUEPRINT_ENDER_MARKER" in prompt
    assert BRAND_CLEAN_INVARIANT in prompt
    assert "STRICT — lock the exact item silhouette" in prompt
    assert "expo_daylight" in prompt


def test_enhance_endpoint_merge_guard_when_enhancer_drops_context(client, auth_headers, db_path, monkeypatch):
    project_id, asset_category_slug = _seed_enhance_scene(db_path)

    class _DroppingEnhancer:
        """LLM/stub yang hanya menulis ulang subjek dan menghapus base context."""

        async def enhance(
            self,
            prompt_raw: str,
            lighting_preset: str = "expo_bright",
            context=None,
            *,
            base_prompt: str | None = None,
            extra_prompt: str | None = None,
        ) -> EnhanceResult:
            return EnhanceResult(
                prompt_enhanced="A beautiful booth, refined and cinematic.",
                negative_prompt="blurry, low quality",
                mode="live",
                provider="stub",
                fallback_reason=None,
                context_brief="",
            )

    monkeypatch.setattr(ai_routes, "get_prompt_enhancer", lambda: _DroppingEnhancer())

    res = client.post(
        "/api/ai/enhance-prompt",
        json={
            "project_id": project_id,
            "prompt_raw": "meja kayu dengan decor bunga",
            "lighting_preset": "expo_daylight",
            "strict_preservation": 85,
        },
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    data = res.json()
    prompt = data["prompt_enhanced"]

    # Base spatial context TIDAK boleh hilang walau stub meringkas
    assert "REFERENCE STYLE DNA" in prompt
    assert "BLUEPRINT_ENDER_MARKER" in prompt
    assert "Meja Ender" in prompt
    assert f"{asset_category_slug} · floor" in prompt
    assert "STRICT OBJECT PRESERVATION" in prompt
    assert BRAND_CLEAN_INVARIANT in prompt
    # Subjek klien tetap verbatim
    assert "CLIENT SUBJECT (preserve verbatim):\nmeja kayu dengan decor bunga" in prompt
    # Tidak terduplikasi basemblok yang sudah ada
    assert prompt.count("REFERENCE STYLE DNA") == 1


def test_enhance_endpoint_without_project_has_no_compiler_metadata(client, auth_headers):
    res = client.post(
        "/api/ai/enhance-prompt",
        json={"prompt_raw": "booth bebas", "lighting_preset": "expo_bright"},
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["compiled_summary"] is None
    assert data["zones_used"] == []
    assert data["reference_applied"] is False
    assert "booth bebas" in data["prompt_enhanced"]


def test_enhance_endpoint_project_not_found(client, auth_headers):
    res = client.post(
        "/api/ai/enhance-prompt",
        json={"project_id": "project-tidak-ada", "prompt_raw": "x"},
        headers=auth_headers,
    )
    assert res.status_code == 404


# ---------------------------------------------------------------------------
# 7. Integrasi endpoint /projects/{project_id}/render
# ---------------------------------------------------------------------------


class _StubRenderAdapter:
    """Provider render sederhana tanpa biaya; cukup menandai job selesai."""

    provider_name = "mock"

    async def render(self, **kwargs):
        from app.services.ai_renderer import RenderResult

        return RenderResult(
            output_png_url="/media/_test_render_output.png",
            render_time_ms=3,
            mode="mock",
            provider="mock",
        )


@pytest.fixture
def stub_render_adapter(monkeypatch):
    monkeypatch.setattr(ai_routes, "get_render_adapter", lambda: _StubRenderAdapter())
    return _StubRenderAdapter()


def _wait_job(client, headers, job_id: str, timeout_s: float = 10.0) -> dict:
    import time

    deadline = time.monotonic() + timeout_s
    last: dict = {}
    while time.monotonic() < deadline:
        res = client.get(f"/api/render-jobs/{job_id}", headers=headers)
        assert res.status_code == 200, res.text
        last = res.json()
        if last["status"] in {"done", "failed"}:
            return last
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} tidak selesai: {last}")


def _create_project_via_api(client, headers, **overrides) -> dict:
    payload = {
        "title": "Booth Render Test",
        "booth_width_cm": 300,
        "booth_length_cm": 300,
        "booth_height_cm": 250,
        "booth_type": "inline",
        "lighting_preset": "expo_daylight",
    }
    payload.update(overrides)
    res = client.post("/api/projects", json=payload, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()


def _seed_render_scene(
    db_path: Path, *, with_placements: bool = True, with_reference: bool = True
) -> dict:
    """Seed proyek render. Return metadata untuk assertion (slugs asli DB)."""

    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        reference = None
        if with_reference:
            ref_category = await _ref_category(
                db, slug="style_render", dimension="style", name="Style Render"
            )
            reference = await _reference(
                db,
                id=f"ref-render-{_token()}",
                category_slug=ref_category.slug,
                category_slugs=[ref_category.slug],
                prompt_blueprint="BLUEPRINT_RENDER_MARKER",
                caption_text="Referensi render",
            )
        floor_category = await _asset_category(
            db, slug="render_floor", zone="floor", name="Lantai Render"
        )
        wall_category = await _asset_category(
            db, slug="render_wall", zone="wall", name="Dinding Render"
        )
        floor = await _asset(
            db,
            user_id,
            name="Meja Render",
            category_slug=floor_category.slug,
            zone="floor",
            dims=(60, 120, 90),
        )
        wall = await _asset(
            db,
            user_id,
            name="Backdrop Render",
            category_slug=wall_category.slug,
            zone="wall",
            dims=(200, 10, 220),
        )
        project = await _project(
            db,
            user_id,
            reference_id=reference.id if reference else None,
            lighting_preset="expo_daylight",
        )
        if with_placements:
            await _placement(db, project.id, floor, 100, 200, 260, 180, z=2)
            await _placement(db, project.id, wall, 400, 60, 180, 240, z=1)
        await db.commit()
        return {
            "project_id": project.id,
            "floor_slug": floor_category.slug,
            "wall_slug": wall_category.slug,
            "reference_id": reference.id if reference else None,
        }

    return _run_async(db_path, _main)


def test_render_saves_compiled_prompt_with_metadata(client, auth_headers, db_path, stub_render_adapter):
    scene = _seed_render_scene(db_path)
    project_id = scene["project_id"]

    accepted = client.post(
        f"/api/projects/{project_id}/render",
        data={
            "prompt_raw": "booth render ekspresif",
            "strictness_level": "0.85",
            "lighting_preset": "expo_daylight",
        },
        files={"composite": ("composite.png", _make_png(), "image/png")},
        headers=auth_headers,
    )
    assert accepted.status_code == 202, accepted.text
    job = _wait_job(client, auth_headers, accepted.json()["job_id"])

    assert job["status"] == "done"
    prompt = job["prompt_hermes_enhanced"] or ""
    assert prompt, "compiled prompt tidak tersimpan di prompt_hermes_enhanced"

    # Subjek klien
    assert "booth render ekspresif" in prompt
    # Aset + zona fisik (manifest 2D -> booth)
    assert "Meja Render" in prompt
    assert "Backdrop Render" in prompt
    assert f'[{scene["floor_slug"]} · floor]' in prompt
    assert f'[{scene["wall_slug"]} · wall]' in prompt
    assert "canvas x 100..360, y 200..380 px" in prompt
    assert "canvas x 400..580, y 60..300 px" in prompt
    # Blueprint + invariant
    assert "BLUEPRINT_RENDER_MARKER" in prompt
    assert BRAND_CLEAN_INVARIANT in prompt
    # Legacy strictness 0.85 -> 85/100
    assert "- Level: 85/100" in prompt
    assert "STRICT — lock the exact item silhouette" in prompt
    assert job["strictness_level"] == 0.85
    # Lighting (default project: intensity 1.0 -> 100/100)
    assert "expo_daylight" in prompt
    assert "- Intensity: 100/100" in prompt

    assert job["provider"] == "mock"


def test_render_unknown_project_returns_404(client, auth_headers, stub_render_adapter):
    accepted = client.post(
        "/api/projects/project-tidak-ada/render",
        data={"prompt_raw": "booth"},
        files={"composite": ("composite.png", _make_png(), "image/png")},
        headers=auth_headers,
    )
    assert accepted.status_code == 404


def test_render_project_reference_override_uses_selected_reference_blueprint(
    client, auth_headers, db_path, stub_render_adapter
):
    scene = _seed_render_scene(db_path, with_placements=False, with_reference=False)
    project_id = scene["project_id"]

    # referensi kedua yang tidak dipasang di proyek
    async def _main(db: AsyncSession):
        user_id = await _user_id(db)
        category = await _ref_category(
            db, slug="style_override", dimension="style", name="Style Override"
        )
        reference = await _reference(
            db,
            id=f"ref-override-{_token()}",
            category_slug=category.slug,
            category_slugs=[category.slug],
            prompt_blueprint="BLUEPRINT_OVERRIDE_MARKER",
            caption_text="Referensi override",
        )
        await db.commit()
        return reference.id

    override_reference_id = _run_async(db_path, _main)

    accepted = client.post(
        f"/api/projects/{project_id}/render",
        data={
            "prompt_raw": "booth dengan override referensi",
            "reference_id": override_reference_id,
            "strictness_level": "0.6",
            "lighting_preset": "warm_boutique",
        },
        files={"composite": ("composite.png", _make_png(), "image/png")},
        headers=auth_headers,
    )
    assert accepted.status_code == 202, accepted.text
    job = _wait_job(client, auth_headers, accepted.json()["job_id"])
    prompt = job["prompt_hermes_enhanced"] or ""

    assert "BLUEPRINT_OVERRIDE_MARKER" in prompt
    assert "Style Override" in prompt
    assert "warm_boutique" in prompt
    assert "booth dengan override referensi" in prompt
    assert "- Level: 60/100" in prompt
    # Proyek tanpa placement tetap graceful
    assert "No assets are placed on the 2D canvas" in prompt


def test_render_empty_project_is_clean(client, auth_headers, db_path, stub_render_adapter):
    project = _create_project_via_api(
        client, auth_headers, title="Booth Kosong Render", lighting_preset="neon_futuristic"
    )

    accepted = client.post(
        f"/api/projects/{project['id']}/render",
        data={
            "prompt_raw": "booth proyek kosong",
            "strictness_level": "0.85",
            "lighting_preset": "neon_futuristic",
        },
        files={"composite": ("composite.png", _make_png(), "image/png")},
        headers=auth_headers,
    )
    assert accepted.status_code == 202, accepted.text
    job = _wait_job(client, auth_headers, accepted.json()["job_id"])

    assert job["status"] == "done"
    prompt = job["prompt_hermes_enhanced"] or ""
    assert "booth proyek kosong" in prompt
    assert "No assets are placed on the 2D canvas" in prompt
    assert "REFERENCE STYLE DNA" not in prompt
    # Brand-Clean Invariant hanya disisipkan di blok referensi
    assert "Brand-clean invariant" not in prompt
    assert "- Level: 85/100" in prompt
    assert "neon_futuristic" in prompt
    assert job["strictness_level"] == 0.85


def test_render_requires_authentication(client):
    response = client.post(
        "/api/projects/project-tidak-ada/render",
        data={"prompt_raw": "booth"},
        files={"composite": ("composite.png", _make_png(), "image/png")},
    )
    assert response.status_code == 401


# ---------------------------------------------------------------------------
# 8. merge_enhanced_prompt (unit)
# ---------------------------------------------------------------------------


def test_merge_enhanced_prompt_reappends_missing_base_and_subject():
    base = "BASE CONTEXT\nREFERENCE STYLE DNA\nitem detail"
    subject = "subjek klien asli"

    merged = merge_enhanced_prompt(
        "A polished booth description.",
        base_prompt=base,
        subject=subject,
        extra_prompt=None,
    )
    assert "A polished booth description." in merged
    assert base in merged
    assert f"CLIENT SUBJECT (preserve verbatim):\n{subject}" in merged


def test_merge_enhanced_prompt_keeps_prompt_when_everything_present():
    base = "BASE CONTEXT"
    subject = "subjek klien"
    prompt = f"{base}\n\nCLIENT SUBJECT (preserve verbatim):\n{subject}"
    assert merge_enhanced_prompt(prompt, base_prompt=base, subject=subject, extra_prompt=None) == prompt


def test_merge_enhanced_prompt_appends_extra_prompt_when_missing():
    merged = merge_enhanced_prompt(
        "Hanya subjek.",
        base_prompt=None,
        subject="subjek klien",
        extra_prompt="arah tambahan",
    )
    assert "arah tambahan" in merged
    assert "CLIENT REFINED DIRECTION (preserve verbatim):" in merged


def test_merge_enhanced_prompt_rejects_empty_llm_output():
    with pytest.raises(ValueError):
        merge_enhanced_prompt("   ", base_prompt=None, subject="subjek", extra_prompt=None)