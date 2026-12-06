"""
Seed data taxonomy (idempotent):
- reference_categories
- asset_categories

Jalankan dari folder backend/:  uv run python scripts/seed_taxonomy.py
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.models import AssetCategory, ReferenceCategory
from app.db.session import AsyncSessionLocal

# Data definition
REFERENCE_CATEGORIES = [
    # Style
    ("style", "eco_wood", "Eco-Wood / Natural", "Eco-Wood / Natural"),
    ("style", "modern_geometric", "Modern Geometric / Corporate", "Modern Geometris / Korporat"),
    ("style", "tech_futuristic", "Tech & Futuristic", "Teknologi & Futuristik"),
    ("style", "minimalist_scandi", "Minimalist / Scandinavian", "Minimalis / Skandinavia"),
    ("style", "luxury_boutique", "Luxury / VIP Boutique", "Luxury / Butik VIP"),
    ("style", "industrial_raw", "Industrial / Urban", "Industrial / Urban"),
    ("style", "playful_pop", "Pop-Art / Playful & Creative", "Pop-Art / Kreatif"),
    ("style", "cultural_ethnic", "Traditional / Cultural", "Tradisional / Kultural"),
    ("style", "modular_r8", "Standard Modular R8", "Standar Modular R8"),
    # Layout
    ("layout", "inline_row", "Inline / Row (1 Side Open)", "Inline / Lorong"),
    ("layout", "corner", "Corner (2 Sides Open)", "Sudut / Corner"),
    ("layout", "peninsula", "Peninsula / End-Cap (3 Sides Open)", "Peninsula / 3 Sisi"),
    ("layout", "island", "Island (4 Sides Open)", "Island / 4 Sisi"),
    ("layout", "double_decker", "Double-Decker (2-Story)", "Bertingkat / Double-Decker"),
    ("layout", "mall_kiosk", "Pop-Up Kiosk / Mall Island", "Kios Pop-Up / Mal"),
    ("layout", "outdoor_pavilion", "Outdoor / Pavilion", "Outdoor / Paviliun"),
    # Structure
    ("structure", "full_canopy", "Full Canopy / Fascia", "Berkanopi Penuh / Fascia"),
    ("structure", "open_backdrop", "Open Backdrop / No Roof", "Open Backdrop / Tanpa Atap"),
    ("structure", "hanging_rigging", "Hanging Rigging / Ceiling Banner", "Hanging Rigging / Gantung"),
    ("structure", "curved_organic", "Curved / Organic Architecture", "Lengkung / Organik"),
    ("structure", "container_modular", "Container / Box Modular", "Kontainer / Modular"),
    # Industry
    ("industry", "government_soe", "Government & SOE", "Pemerintahan & BUMN"),
    ("industry", "tech_startup", "Technology & Startup", "Teknologi & Startup"),
    ("industry", "fnb_culinary", "F&B / Cafe & Culinary", "F&B / Kafe & Kuliner"),
    ("industry", "automotive_heavy", "Automotive & Machinery", "Otomotif & Alat Berat"),
    ("industry", "property_construction", "Property & Construction", "Properti & Konstruksi"),
    ("industry", "fashion_beauty", "Fashion & Cosmetics", "Fashion & Kosmetik"),
    ("industry", "health_pharma", "Healthcare & Pharma", "Kesehatan & Farmasi"),
    ("industry", "retail_sme", "Retail & SME", "UMKM & Retail"),
    # Size
    ("size", "size_mini", "Mini (2x2m – 3x3m)", "Mini 4–9 m²"),
    ("size", "size_medium", "Medium (3x6m – 4x4m)", "Medium 12–24 m²"),
    ("size", "size_large", "Large (6x6m – 6x9m)", "Besar 36–54 m²"),
    ("size", "size_pavilion", "Pavilion (>54 m²)", "Paviliun >54 m²"),
]

ASSET_CATEGORIES = [
    ("furniture_seating", "Furniture & Seating", "Furnitur & Tempat Duduk", "floor", 60, 60, 85, "chair,stool,bar stool,sofa,pouf,lounge chair,round table,coffee table,bangku,kursi,meja"),
    ("counters_displays", "Counters & Display Racks", "Meja Layanan & Pajangan", "floor", 120, 60, 100, "reception desk,display counter,shelving rack,glass showcase,pedestal,plinth,brochure stand,rak pajang,etalase"),
    ("electronics_av", "Electronics & Audio-Visual", "Elektronik & Audio-Visual", "wall", 120, 15, 75, "LED wall,videotron,smart TV,monitor,standing digital signage,touchscreen kiosk,speaker,laptop,layar"),
    ("lighting_fixtures", "Lighting Fixtures", "Pencahayaan / Lampu", "ceiling", 40, 40, 50, "pendant lamp,track spotlight,standing lamp,LED strip,neon flex,lightbox,lampu gantung,lampu sorot"),
    ("structural_arch", "Structural & Architecture", "Struktur & Arsitektur", "structural", 300, 30, 250, "canopy,fascia,partition wall,wood slat wall,pillar,raised floor,carpet,parquet,kanopi,partisi,tiang"),
    ("branding_graphics", "Branding & Graphics", "Branding & Grafis", "wall", 150, 10, 100, "3D logo,backdrop wall,X-banner,roll-up banner,poster frame,hanging sign,signage,spanduk"),
    ("decor_props", "Decor & Props", "Dekorasi & Properti", "flexible", 60, 60, 120, "painting,artwork,potted plant,hanging greenery,vertical garden,rug,mascot,statue,coffee machine,lukisan,tanaman"),
    ("hero_products", "Hero Products & Merch", "Produk Utama & Merch", "tabletop", 30, 30, 40, "product packaging,bottle,pouch,box,prototype,mannequin,material sample,merchandise,kemasan,barang pameran"),
]


async def main() -> None:
    async with AsyncSessionLocal() as db:
        created: list[str] = []

        # --- Reference Categories ---
        for dimension, slug, name, name_id in REFERENCE_CATEGORIES:
            existing = (await db.execute(select(ReferenceCategory).where(ReferenceCategory.slug == slug))).scalar_one_or_none()
            if existing is None:
                db.add(ReferenceCategory(
                    dimension=dimension,
                    slug=slug,
                    name=name,
                    name_id=name_id
                ))
                created.append(f"ref_cat:{slug}")

        # --- Asset Categories ---
        for slug, name, name_id, zone, w, d, h, keywords in ASSET_CATEGORIES:
            existing = (await db.execute(select(AssetCategory).where(AssetCategory.slug == slug))).scalar_one_or_none()
            if existing is None:
                db.add(AssetCategory(
                    slug=slug,
                    name=name,
                    name_id=name_id,
                    placement_zone=zone,
                    default_width_cm=w,
                    default_depth_cm=d,
                    default_height_cm=h,
                    keywords=keywords
                ))
                created.append(f"asset_cat:{slug}")

        await db.commit()
    
    print(f"seed taxonomy selesai. entri baru: {len(created)}")
    for c in created:
        print("  +", c)

if __name__ == "__main__":
    asyncio.run(main())
