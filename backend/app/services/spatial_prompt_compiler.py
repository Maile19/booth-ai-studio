"""Spatial Prompt Compiler — deterministic, 100% DB-driven render prompt builder.

The compiler turns a project's live database state (curated reference, taxonomy,
canvas placements, user assets, asset categories, lighting sliders) into a single
grounded prompt for the image provider. No category/style dictionary lives in this
module: asset and reference categories are always resolved through
``asset_categories`` / ``reference_categories`` rows.

Design rules
------------
* Deterministic: same DB state + same overrides => same prompt (no randomness,
  stable ordering by ``z_index`` then asset name/id).
* Graceful: works with no reference, a legacy reference without
  ``prompt_blueprint``, zero placements, or unresolvable taxonomy slugs.
* Additive: the user's prompt text is always embedded verbatim and never
  discarded. ``compiled_summary`` / ``zones_used`` / ``reference_applied`` are
  returned as metadata for the API layer.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    AssetCategory,
    CanvasPlacement,
    CuratedReference,
    Project,
    ReferenceCategory,
    UserAsset,
)

PROMPT_VERSION = "spatial-v1"
COMPILER_NAME = "spatial_prompt_compiler"

DEFAULT_CANVAS_WIDTH = 1024.0
DEFAULT_CANVAS_HEIGHT = 768.0
MAX_PROMPT_ITEMS = 120

# Canonical five reference dimensions. The dimension values themselves come from
# the DB; this only fixes display order so output is deterministic.
DIMENSION_ORDER: tuple[str, ...] = ("style", "layout", "structure", "industry", "size")

# Physical placement rules mandated for the six canonical zones. These are
# semantic placement rules, not category/style dictionaries: every zone is still
# resolved from ``asset_categories.placement_zone`` at runtime.
ZONE_DIRECTIVES: dict[str, str] = {
    "floor": (
        "Grounded firmly on the booth flooring with natural contact shadows and no floating."
    ),
    "wall": (
        "Mounted flush against the booth backdrop or partition wall at eye/display height."
    ),
    "ceiling": (
        "Suspended securely from the overhead canopy, rigging, or ceiling truss with "
        "downward illumination and drop shadows."
    ),
    "tabletop": (
        "Resting stably on top of a display counter, pedestal, shelf, or table surface."
    ),
    "structural": (
        "Integrated as primary booth architecture (canopy, fascia, partition, slat wall, "
        "or raised floor)."
    ),
    "flexible": (
        "Positioned naturally per the canvas layout and surrounding booth elements."
    ),
}

DEFAULT_ZONE_DIRECTIVE = (
    "Positioned naturally per the canvas layout and surrounding booth elements."
)

# Lighting presets named by the product (plus the four legacy presets already
# stored on projects). Only lighting semantics live here; style/category names
# are never hardcoded.
LIGHTING_PRESETS: dict[str, dict[str, Any]] = {
    "expo_daylight": {
        "cue": (
            "neutral expo daylight, bright airy booth interior, soft even key light, "
            "gentle shadow falloff, crisp white balance"
        ),
        "cool_k": 5600,
        "warm_k": 4500,
        "accent": "neutral daylight, no colored gel",
    },
    "warm_boutique": {
        "cue": (
            "warm boutique ambience, golden cozy glow, wood and fabric textures, "
            "intimate exhibition mood, soft amber fill"
        ),
        "cool_k": 3200,
        "warm_k": 2200,
        "accent": "warm amber practicals, no cool tint",
    },
    "dramatic_spotlight": {
        "cue": (
            "high-contrast dramatic spotlight, dark backdrop, focused warm beam, "
            "deep shadows, moody theatrical booth lighting"
        ),
        "cool_k": 4300,
        "warm_k": 2200,
        "accent": "focused warm key with deep falloff",
    },
    "neon_futuristic": {
        "cue": (
            "neon futuristic lighting, cyan and magenta LED accents, glowing edges, "
            "futuristic tech booth, cinematic night atmosphere"
        ),
        "cool_k": 6500,
        "warm_k": 3000,
        "accent": "cyan and magenta LED edge accents",
        "neon": True,
    },
    # Legacy presets kept so existing projects keep receiving precise cues.
    "expo_bright": {
        "cue": (
            "clean studio exhibition lighting, 5500K daylight LED overhead, sharp "
            "reflections, high contrast architecture photography"
        ),
        "cool_k": 5600,
        "warm_k": 4500,
        "accent": "neutral studio LED, no colored gel",
    },
    "warm_gallery": {
        "cue": (
            "warm ambient spotlights, 3200K tungsten museum lighting, cozy timber "
            "texture accents, soft golden shadows, interior design showcase"
        ),
        "cool_k": 3200,
        "warm_k": 2200,
        "accent": "warm tungsten practicals",
    },
    "tech_neon": {
        "cue": (
            "futuristic cybernetic neon blue and magenta ambient edge lighting, dark "
            "slate background, matte metallic surfaces, ray-traced reflections"
        ),
        "cool_k": 6500,
        "warm_k": 3000,
        "accent": "cyan and magenta neon edge accents",
        "neon": True,
    },
    "daylight_atrium": {
        "cue": (
            "natural sunlight streaming through a glass ceiling, soft atmospheric "
            "volumetric rays, bright spacious exhibition hall, realistic shadow falloff"
        ),
        "cool_k": 5600,
        "warm_k": 4500,
        "accent": "natural daylight through glazing",
    },
}

FINISH_DIRECTIVE = (
    "Photorealistic architectural exhibition photography: natural expo hall ambient "
    "context, exhibition booth / trade show stand with temporary modular expo "
    "architecture, front elevation composition, realistic textures (wood grain, "
    "brushed metal, fabric, painted concrete), accurate contact shadows and "
    "ambient occlusion, crisp edge highlights, zero cartoon/plastic smoothing, "
    "wide eye-level commercial trade-show lens, 35-50mm equivalent at f/8, "
    "natural perspective, high-resolution architectural render. AVOID: residential "
    "houses and porches, permanent building facades, street views, permanent "
    "interiors, phone/diner/toll booth homonyms, wedding or party stages, "
    "isometric/floorplan views, and isolated single furniture without booth "
    "architecture."
)

BRAND_CLEAN_INVARIANT = (
    "Adopt ONLY the booth architecture, materials, structural framing, lighting accents, "
    "and camera perspective from the reference style — NEVER copy third-party logos, "
    "URLs, or signage text from the reference."
)


# --------------------------------------------------------------------------- #
# Value helpers
# --------------------------------------------------------------------------- #


def _parse_json_list(value: Any) -> list[str]:
    """Accept a list, a JSON-encoded list/string, or a bare slug."""
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return [text]
        if isinstance(parsed, list):
            return [str(item).strip() for item in parsed if str(item).strip()]
        if parsed:
            return [str(parsed)]
    return []


def _to_float(value: Any, default: float | None = None) -> float | None:
    if value is None:
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(parsed) or math.isinf(parsed):
        return default
    return parsed


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def normalize_preservation(value: float | None, default: int = 85) -> int:
    """Normalize a strict-preservation value to an integer 0-100.

    Values in (0, 1] are treated as fractions (0.85 -> 85) so both the historical
    0-1 UI scale and the documented 0-100 scale work without ambiguity for 0.
    """
    if value is None:
        return default
    parsed = _to_float(value)
    if parsed is None:
        return default
    if 0.0 < parsed <= 1.0:
        parsed *= 100.0
    return int(round(_clamp(parsed, 0.0, 100.0)))


def _dimension_label(dimension: str) -> str:
    return (dimension or "other").replace("_", " ").strip().title()


def _horizontal_zone(x_ratio: float) -> str:
    if x_ratio < 0.12:
        return "far-left"
    if x_ratio < 0.32:
        return "left"
    if x_ratio <= 0.68:
        return "center"
    if x_ratio < 0.88:
        return "right"
    return "far-right"


def _depth_zone(y_ratio: float) -> str:
    if y_ratio < 0.33:
        return "far depth (back)"
    if y_ratio < 0.66:
        return "mid depth"
    return "near foreground"


def _layer_label(z_index: int, min_z: int, max_z: int) -> str:
    if min_z == max_z:
        return f"only layer (z={z_index})"
    if z_index == max_z:
        return f"top layer (z={z_index})"
    if z_index == min_z:
        return f"base layer (z={z_index})"
    return f"mid layer (z={z_index})"


def _format_cm(value: float | None) -> str:
    if value is None:
        return "?"
    return f"{value:g}"


def _resolve_asset_dimensions(
    asset: UserAsset, category: AssetCategory | None
) -> tuple[float, float, float]:
    length = _to_float(asset.dim_length_cm)
    width = _to_float(asset.dim_width_cm)
    height = _to_float(asset.dim_height_cm)
    if length and width and height:
        return length, width, height
    default_length = _to_float(category.default_width_cm, 0) if category else 0
    default_depth = _to_float(category.default_depth_cm, 0) if category else 0
    default_height = _to_float(category.default_height_cm, 0) if category else 0
    return (
        length or default_length,
        width or default_depth,
        height or default_height,
    )


# --------------------------------------------------------------------------- #
# Result types
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class SpatialManifestItem:
    """Normalized spatial description of one placed canvas item."""

    asset_id: str
    placement_id: str
    name: str
    category_slug: str
    category_name: str
    placement_zone: str
    length_cm: float
    width_cm: float
    height_cm: float
    pos_x_px: float
    pos_y_px: float
    width_px: float
    height_px: float
    rotation_deg: float
    z_index: int
    flip_x: bool
    x_ratio: float
    y_ratio: float
    horizontal_zone: str
    depth_zone: str
    layer_label: str
    directive: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "placement_id": self.placement_id,
            "name": self.name,
            "category_slug": self.category_slug,
            "category_name": self.category_name,
            "placement_zone": self.placement_zone,
            "dimensions_cm": {
                "length": self.length_cm,
                "width": self.width_cm,
                "height": self.height_cm,
            },
            "canvas": {
                "x": self.pos_x_px,
                "y": self.pos_y_px,
                "width": self.width_px,
                "height": self.height_px,
                "rotation_deg": self.rotation_deg,
                "z_index": self.z_index,
                "flip_x": self.flip_x,
                "x_ratio": round(self.x_ratio, 4),
                "y_ratio": round(self.y_ratio, 4),
            },
            "spatial_cue": {
                "horizontal": self.horizontal_zone,
                "depth": self.depth_zone,
                "layer": self.layer_label,
            },
            "placement_directive": self.directive,
        }


@dataclass(frozen=True, slots=True)
class SpatialPromptResult:
    """Compiled prompt plus machine-readable provenance."""

    prompt: str
    context_block: str
    compiled_summary: dict[str, Any]
    zones_used: tuple[str, ...] = ()
    reference_applied: bool = False
    reference_id: str | None = None
    blueprint_applied: bool = False
    asset_count: int = 0
    placement_count: int = 0
    user_prompt: str = ""
    refined_prompt: str | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def manifest(self) -> list[dict[str, Any]]:
        """Per-item spatial manifest (JSON-safe)."""
        return list(self.compiled_summary.get("items", []))

    @property
    def full_prompt(self) -> str:
        return self.prompt


# --------------------------------------------------------------------------- #
# Query helpers
# --------------------------------------------------------------------------- #


async def _load_project(db: AsyncSession, project_id: str) -> Project:
    project = await db.get(Project, project_id)
    if project is None:
        raise LookupError(f"Project not found: {project_id}")
    return project


async def _load_reference(
    db: AsyncSession, reference_id: str | None
) -> tuple[CuratedReference | None, list[str]]:
    warnings: list[str] = []
    if not reference_id:
        return None, warnings
    reference = await db.get(CuratedReference, reference_id)
    if reference is None:
        warnings.append(f"Reference not found: {reference_id}")
        return None, warnings
    return reference, warnings


async def _load_taxonomy(
    db: AsyncSession, slugs: Sequence[str]
) -> tuple[dict[str, ReferenceCategory], list[str]]:
    """Resolve reference slugs against live, active reference_categories."""
    unique = list(dict.fromkeys(slug for slug in slugs if slug))
    if not unique:
        return {}, []
    result = await db.execute(
        select(ReferenceCategory).where(
            ReferenceCategory.slug.in_(unique),
            ReferenceCategory.is_active.is_(True),
        )
    )
    resolved = {row.slug: row for row in result.scalars().all()}
    unresolved = [slug for slug in unique if slug not in resolved]
    return resolved, unresolved


async def _load_manifest(
    db: AsyncSession, project_id: str, canvas_width: float, canvas_height: float
) -> list[SpatialManifestItem]:
    result = await db.execute(
        select(CanvasPlacement, UserAsset, AssetCategory)
        .join(UserAsset, CanvasPlacement.asset_id == UserAsset.id)
        .outerjoin(AssetCategory, AssetCategory.slug == UserAsset.category_slug)
        .where(CanvasPlacement.project_id == project_id)
        .order_by(
            CanvasPlacement.z_index.asc(),
            UserAsset.name.asc(),
            CanvasPlacement.id.asc(),
        )
    )
    rows = result.all()

    z_values = [int(row.CanvasPlacement.z_index) for row in rows]
    min_z = min(z_values) if z_values else 0
    max_z = max(z_values) if z_values else 0
    items: list[SpatialManifestItem] = []
    for placement, asset, category in rows:
        zone = (
            category.placement_zone
            if category is not None and category.placement_zone
            else (asset.placement_zone or "flexible")
        )
        length, width, height = _resolve_asset_dimensions(asset, category)
        left = max(0.0, float(placement.pos_x_px))
        top = max(0.0, float(placement.pos_y_px))
        item_width = max(0.0, float(placement.width_px))
        item_height = max(0.0, float(placement.height_px))
        center_x = left + item_width / 2.0
        center_y = top + item_height / 2.0
        x_ratio = _clamp(center_x / canvas_width, 0.0, 1.0) if canvas_width > 0 else 0.5
        y_ratio = _clamp(center_y / canvas_height, 0.0, 1.0) if canvas_height > 0 else 0.5

        category_slug = (
            category.slug
            if category is not None
            else (asset.category_slug or "unclassified")
        )
        category_name = (
            category.name
            if category is not None
            else (asset.category_slug or "Unclassified asset")
        )
        directive = ZONE_DIRECTIVES.get(zone, DEFAULT_ZONE_DIRECTIVE)
        items.append(
            SpatialManifestItem(
                asset_id=asset.id,
                placement_id=placement.id,
                name=asset.name or "Untitled asset",
                category_slug=category_slug,
                category_name=category_name,
                placement_zone=zone,
                length_cm=round(length, 2),
                width_cm=round(width, 2),
                height_cm=round(height, 2),
                pos_x_px=round(left, 2),
                pos_y_px=round(top, 2),
                width_px=round(item_width, 2),
                height_px=round(item_height, 2),
                rotation_deg=round(float(placement.rotation_deg), 2),
                z_index=int(placement.z_index),
                flip_x=bool(placement.flip_x),
                x_ratio=round(x_ratio, 4),
                y_ratio=round(y_ratio, 4),
                horizontal_zone=_horizontal_zone(x_ratio),
                depth_zone=_depth_zone(y_ratio),
                layer_label=_layer_label(int(placement.z_index), min_z, max_z),
                directive=directive,
            )
        )
    return items


def _format_manifest_item(index: int, item: SpatialManifestItem) -> str:
    rotation = (
        f"{item.rotation_deg:g}°"
        if abs(item.rotation_deg) > 0.01
        else "0° (no rotation)"
    )
    flip = "mirrored" if item.flip_x else "not mirrored"
    return (
        f'{index}. "{item.name}" [{item.category_slug} · {item.placement_zone}] — '
        f"{_format_cm(item.length_cm)} x {_format_cm(item.width_cm)} x "
        f"{_format_cm(item.height_cm)} cm (L x W x H); "
        f"canvas x {item.pos_x_px:g}..{item.pos_x_px + item.width_px:g}, "
        f"y {item.pos_y_px:g}..{item.pos_y_px + item.height_px:g} px, "
        f"center ({item.x_ratio:.2f}, {item.y_ratio:.2f}) normalized; "
        f"rotation {rotation}, {flip}, layer {item.layer_label}; "
        f"spatial cue {item.horizontal_zone}, {item.depth_zone}, {item.layer_label}. "
        f"Placement: {item.directive}"
    )


def _build_reference_block(
    reference: CuratedReference | None,
    taxonomy: dict[str, ReferenceCategory],
    unresolved_slugs: Sequence[str],
) -> str | None:
    if reference is None:
        return None

    slugs = _parse_json_list(reference.category_slugs) or [
        reference.category_slug
    ] if reference.category_slug else []
    # Preserve the reference's declared order, then any unresolved extras.
    ordered: list[str] = []
    for slug in slugs:
        if slug not in ordered:
            ordered.append(slug)
    for slug in unresolved_slugs:
        if slug not in ordered:
            ordered.append(slug)

    by_dimension: dict[str, list[str]] = {}
    for slug in ordered:
        category = taxonomy.get(slug)
        if category is None:
            continue
        by_dimension.setdefault(category.dimension or "other", []).append(slug)

    ordered_dimensions = [d for d in DIMENSION_ORDER if d in by_dimension]
    ordered_dimensions += sorted(d for d in by_dimension if d not in DIMENSION_ORDER)

    lines: list[str] = ["REFERENCE STYLE DNA (CuratedReference, resolved from reference_categories)"]
    caption = (reference.caption_text or "").strip()
    category_slug = reference.category_slug or ""
    lines.append(f"- Reference: {caption or category_slug or reference.id}")
    lines.append(f"- Primary category: {category_slug or 'unspecified'}")
    if reference.image_url:
        lines.append(f"- Reference image: {reference.image_url}")
    if reference.lighting_profile:
        lines.append(f"- Reference lighting profile: {reference.lighting_profile}")

    if ordered_dimensions:
        lines.append("- Active style taxonomy (labels/descriptions from reference_categories):")
        for dimension in ordered_dimensions:
            for slug in by_dimension[dimension]:
                category = taxonomy.get(slug)
                if category is None:
                    continue
                name = category.name or slug
                description = (category.description or "").strip()
                if description:
                    lines.append(
                        f"  - {_dimension_label(dimension)}: {name} — {description}"
                    )
                else:
                    lines.append(f"  - {_dimension_label(dimension)}: {name}")
    else:
        lines.append(
            "- Active style taxonomy: no active reference_categories rows matched the "
            "reference slugs; rely on the reference image and blueprint only."
        )

    if unresolved_slugs:
        lines.append(
            "- Unresolved taxonomy slugs (not in active reference_categories): "
            + ", ".join(unresolved_slugs)
        )

    blueprint = (reference.prompt_blueprint or "").strip()
    if blueprint:
        lines.append("- Style DNA (prompt_blueprint):")
        for line in blueprint.splitlines() or [blueprint]:
            lines.append(f"  {line}")
    else:
        lines.append(
            "- Style DNA (prompt_blueprint): not available for this legacy reference; "
            "derive style only from the taxonomy above and the reference image."
        )

    lines.append(f"- Brand-clean invariant: {BRAND_CLEAN_INVARIANT}")
    return "\n".join(lines)


def _build_spatial_block(
    items: Sequence[SpatialManifestItem],
    canvas_width: float,
    canvas_height: float,
) -> tuple[str, list[str]]:
    if not items:
        return (
            "SPATIAL LAYOUT (2D canvas -> physical booth)\n"
            "No assets are placed on the 2D canvas. Compose the booth freely around the "
            "reference, lighting, and strict-preservation context; do not invent placed "
            "items that contradict the client subject."
        ), []

    zone_counts: dict[str, int] = {}
    for item in items:
        zone_counts[item.placement_zone] = zone_counts.get(item.placement_zone, 0) + 1
    zones_used = sorted(zone_counts)
    lines = [
        "SPATIAL LAYOUT (2D canvas -> physical booth)",
        f"Canvas: {canvas_width:g} x {canvas_height:g} px logical stage; "
        f"{len(items)} placed asset(s); zones: {', '.join(zones_used)}.",
    ]
    for index, item in enumerate(items[:MAX_PROMPT_ITEMS], start=1):
        lines.append(_format_manifest_item(index, item))
    if len(items) > MAX_PROMPT_ITEMS:
        lines.append(
            f"... and {len(items) - MAX_PROMPT_ITEMS} additional placed item(s) omitted "
            "from this prompt window; preserve their identity and relative layout."
        )
    return "\n".join(lines), zones_used


def _build_lighting_block(
    preset: str,
    intensity: float,
    warmth: float,
    ambience: float,
) -> str:
    config = LIGHTING_PRESETS.get(preset)
    if config is None:
        config = {
            "cue": (
                f"custom lighting preset '{preset}' translated from the editor sliders, "
                "with balanced key/fill and natural material response"
            ),
            "cool_k": 5000,
            "warm_k": 3500,
            "accent": "balanced accent lighting",
        }

    temperature = int(round(config["cool_k"] + (config["warm_k"] - config["cool_k"]) * warmth))
    intensity_pct = int(round(_clamp(intensity, 0.0, 1.0) * 100))
    ambience_pct = int(round(_clamp(ambience, 0.0, 1.0) * 100))
    warmth_pct = int(round(_clamp(warmth, 0.0, 1.0) * 100))

    if intensity_pct >= 85:
        intensity_note = "strong key light with a clear focal pool"
    elif intensity_pct >= 45:
        intensity_note = "moderate key light with soft falloff"
    elif intensity_pct > 0:
        intensity_note = "low, heavily diffused ambient light"
    else:
        intensity_note = "minimal practical light (near-dark exposure)"

    if ambience_pct >= 70:
        ambience_note = f"{ambience_pct}% ambient fill, soft and low-contrast shadows"
    elif ambience_pct >= 30:
        ambience_note = f"{ambience_pct}% ambient fill, balanced contrast"
    else:
        ambience_note = f"{ambience_pct}% ambient fill, deeper shadows and more contrast"

    lines = [
        "LIGHTING & MOOD",
        f"- Preset: {preset}",
    ]
    if config.get("neon"):
        lines.append(
            f"- Color temperature: 6500K cyber base with cyan/magenta LED accents "
            f"(warmth {warmth_pct}/100)"
        )
    else:
        lines.append(f"- Color temperature: {temperature}K (warmth {warmth_pct}/100)")
    lines.extend(
        [
            f"- Intensity: {intensity_pct}/100 — {intensity_note}",
            f"- Ambience: {ambience_pct}/100 — {ambience_note}",
            f"- Accent direction: {config['accent']}",
            f"- Overall: {config['cue']}.",
        ]
    )
    if config.get("neon"):
        lines.append(
            f"- Neon accent intensity: {max(10, ambience_pct)}% with cyan/magenta edge glow "
            "and specular highlights on metal/glass."
        )
    return "\n".join(lines)


def _build_strict_block(strict_preservation: int) -> str:
    if strict_preservation >= 75:
        directive = (
            "STRICT — lock the exact item silhouette, geometry, proportions, colors, "
            "materials, and spatial positions from the 2D layout. Do not relocate, "
            "rescale, add, remove, or invent objects."
        )
    elif strict_preservation >= 40:
        directive = (
            "MODERATE — keep every placed item recognizable and in its correct zone/area; "
            "allow natural perspective and material blending, but do not remove, relocate "
            "key items, or invent new objects."
        )
    else:
        directive = (
            "LOOSE — favor natural perspective and prop integration while keeping all "
            "placed items recognizable; minor repositioning and material interpretation "
            "are acceptable, but do not remove the subject."
        )
    return (
        "STRICT OBJECT PRESERVATION\n"
        f"- Level: {strict_preservation}/100\n"
        f"- Directive: {directive}"
    )


def _assemble_prompt(
    reference_block: str | None,
    spatial_block: str,
    lighting_block: str,
    strict_block: str,
    user_prompt: str,
    refined_prompt: str | None,
) -> tuple[str, str]:
    context_parts = [
        "Photorealistic architectural render of a virtual exhibition booth "
        "(AI Render Studio — spatial prompt compiler).",
    ]
    if reference_block:
        context_parts.append(reference_block)
    context_parts.append(spatial_block)
    context_parts.append(lighting_block)
    context_parts.append(strict_block)
    context_parts.append(FINISH_DIRECTIVE)

    context_block = "\n\n".join(context_parts)

    subject_parts = [f"CLIENT SUBJECT (preserve verbatim):\n{user_prompt.strip()}"]
    if refined_prompt and refined_prompt.strip():
        if refined_prompt.strip() != user_prompt.strip():
            subject_parts.append(
                "CLIENT REFINED DIRECTION (preserve verbatim):\n"
                f"{refined_prompt.strip()}"
            )
    full_prompt = context_block + "\n\n" + "\n\n".join(subject_parts)
    return full_prompt, context_block


# --------------------------------------------------------------------------- #
# Public compiler
# --------------------------------------------------------------------------- #


async def compile_spatial_prompt(
    db: AsyncSession,
    project_id: str,
    *,
    reference_id: str | None = None,
    user_prompt: str | None = None,
    client_refined_prompt: str | None = None,
    lighting_preset: str | None = None,
    lighting_intensity: float | None = None,
    lighting_warmth: float | None = None,
    lighting_ambience: float | None = None,
    strict_preservation: float | None = None,
    canvas_width: float | None = None,
    canvas_height: float | None = None,
) -> SpatialPromptResult:
    """Compile a grounded, spatial render prompt for ``project_id``.

    Parameters are optional overrides; missing values fall back to the live project
    row. The user prompt is always embedded verbatim.
    """
    warnings: list[str] = []
    project = await _load_project(db, project_id)

    resolved_width = _to_float(canvas_width, DEFAULT_CANVAS_WIDTH) or DEFAULT_CANVAS_WIDTH
    resolved_height = _to_float(canvas_height, DEFAULT_CANVAS_HEIGHT) or DEFAULT_CANVAS_HEIGHT
    resolved_width = _clamp(resolved_width, 1.0, 10000.0)
    resolved_height = _clamp(resolved_height, 1.0, 10000.0)

    # --- reference --------------------------------------------------------
    requested_reference_id = reference_id or project.reference_id
    reference, ref_warnings = await _load_reference(db, requested_reference_id)
    warnings.extend(ref_warnings)
    if reference is None and reference_id and reference_id != project.reference_id:
        # The caller explicitly asked for a reference that does not exist: keep the
        # project selection as a graceful fallback instead of failing the render.
        fallback, fallback_warnings = await _load_reference(db, project.reference_id)
        reference = fallback
        warnings.extend(fallback_warnings)
        if fallback is not None:
            warnings.append(
                f"Requested reference {reference_id} unavailable; using project reference."
            )

    slugs: list[str] = []
    if reference is not None:
        slugs = _parse_json_list(reference.category_slugs) or (
            [reference.category_slug] if reference.category_slug else []
        )
    taxonomy, unresolved = await _load_taxonomy(db, slugs)
    warnings.extend(f"Unresolved reference taxonomy slug: {slug}" for slug in unresolved)

    reference_block = _build_reference_block(
        reference, taxonomy, unresolved
    )

    # --- spatial manifest --------------------------------------------------
    items = await _load_manifest(db, project_id, resolved_width, resolved_height)
    spatial_block, zones_used = _build_spatial_block(
        items, resolved_width, resolved_height
    )
    if not items:
        warnings.append("No canvas placements found; composing without a spatial manifest.")

    # --- lighting ----------------------------------------------------------
    resolved_preset = (
        lighting_preset
        or project.lighting_preset
        or "expo_daylight"
    )
    resolved_intensity = _clamp(
        _to_float(lighting_intensity, _to_float(project.light_intensity, 1.0) or 1.0),
        0.0,
        1.0,
    )
    resolved_warmth = _clamp(
        _to_float(lighting_warmth, _to_float(project.light_warmth, 0.5) or 0.5),
        0.0,
        1.0,
    )
    resolved_ambience = _clamp(
        _to_float(lighting_ambience, _to_float(project.light_ambience, 0.5) or 0.5),
        0.0,
        1.0,
    )
    lighting_block = _build_lighting_block(
        resolved_preset,
        resolved_intensity,
        resolved_warmth,
        resolved_ambience,
    )

    # --- strict preservation ----------------------------------------------
    resolved_preservation = normalize_preservation(strict_preservation, default=85)
    strict_block = _build_strict_block(resolved_preservation)

    # --- subject -----------------------------------------------------------
    subject = (user_prompt or "").strip()
    if not subject:
        subject = (project.title or "").strip() or "virtual exhibition booth"
    refined = (client_refined_prompt or "").strip() or None
    if refined and refined == subject:
        refined = None

    full_prompt, context_block = _assemble_prompt(
        reference_block,
        spatial_block,
        lighting_block,
        strict_block,
        subject,
        refined,
    )

    blueprint_applied = bool(reference and (reference.prompt_blueprint or "").strip())
    zones_used_tuple = tuple(zones_used)
    compiled_summary: dict[str, Any] = {
        "compiler": COMPILER_NAME,
        "prompt_version": PROMPT_VERSION,
        "project_id": project_id,
        "project_title": project.title,
        "reference_applied": reference is not None,
        "reference_id": reference.id if reference else None,
        "blueprint_applied": blueprint_applied,
        "asset_count": len({item.asset_id for item in items}),
        "placement_count": len(items),
        "zones_used": zones_used_tuple,
        "zone_counts": {
            zone: sum(1 for item in items if item.placement_zone == zone)
            for zone in zones_used_tuple
        },
        "lighting": {
            "preset": resolved_preset,
            "intensity": round(resolved_intensity, 4),
            "warmth": round(resolved_warmth, 4),
            "ambience": round(resolved_ambience, 4),
        },
        "strict_preservation": resolved_preservation,
        "canvas": {
            "width": round(resolved_width, 2),
            "height": round(resolved_height, 2),
        },
        "user_prompt": subject,
        "refined_prompt_included": bool(refined),
        "prompt_chars": len(full_prompt),
        "context_chars": len(context_block),
        "warnings": list(warnings),
        "items": [item.as_dict() for item in items[:MAX_PROMPT_ITEMS]],
    }

    return SpatialPromptResult(
        prompt=full_prompt,
        context_block=context_block,
        compiled_summary=compiled_summary,
        zones_used=zones_used_tuple,
        reference_applied=reference is not None,
        reference_id=reference.id if reference else None,
        blueprint_applied=blueprint_applied,
        asset_count=len({item.asset_id for item in items}),
        placement_count=len(items),
        user_prompt=subject,
        refined_prompt=refined,
        warnings=tuple(warnings),
    )


__all__ = [
    "BRAND_CLEAN_INVARIANT",
    "COMPILER_NAME",
    "DEFAULT_CANVAS_HEIGHT",
    "DEFAULT_CANVAS_WIDTH",
    "DIMENSION_ORDER",
    "FINISH_DIRECTIVE",
    "LIGHTING_PRESETS",
    "MAX_PROMPT_ITEMS",
    "PROMPT_VERSION",
    "SpatialManifestItem",
    "SpatialPromptResult",
    "ZONE_DIRECTIVES",
    "compile_spatial_prompt",
    "normalize_preservation",
]