"""Seed data awal (idempotent): 1 admin, 1 demo user, harga dasar RAB, placeholder referensi.

Jalankan dari folder backend/:  uv run python scripts/seed.py

CATATAN KEBIJAKAN TAMPAK DEPAN: script offline ini menulis langsung ke
`curated_references` dan mem-bypass gate tampak depan API. Placeholder di sini
bukan gambar katalog (URL placehold.co) dan harus hanya berisi aset sintetik
yang ditinjau manual sebagai tampak depan. Jangan pakai script ini untuk
mengimpor foto nyata.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.db.models import CuratedReference, RabPricingConfig, User  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402

ADMIN_EMAIL = os.getenv("SEED_ADMIN_EMAIL", "admin@booth.local")
ADMIN_PASSWORD = os.getenv("SEED_ADMIN_PASSWORD", "Admin#2026")
DEMO_EMAIL = os.getenv("SEED_DEMO_EMAIL", "demo@booth.local")
DEMO_PASSWORD = os.getenv("SEED_DEMO_PASSWORD", "Demo#2026")

RAB_ITEMS: list[tuple[str, str, str, int]] = [
    ("wall_m2", "Dinding partisi (panel + finishing)", "m2", 850_000),
    ("floor_carpet_m2", "Lantai karpet pameran", "m2", 275_000),
    ("floor_vinyl_m2", "Lantai vinyl / parket", "m2", 420_000),
    ("ceiling_m2", "Ceiling rangka + penutup", "m2", 650_000),
    ("lighting_spot", "Lampu spot LED + instalasi", "titik", 375_000),
    ("lighting_strip", "LED strip aksen", "meter", 185_000),
    ("truss_m", "Rangka truss aluminium", "meter", 550_000),
    ("backdrop_m2", "Backdrop / graphic printing", "m2", 325_000),
    ("counter_unit", "Counter / meja resepsionis", "unit", 2_400_000),
    ("shelving_unit", "Rak display", "unit", 1_650_000),
    ("electricity_day", "Sewa daya listrik", "hari", 900_000),
    ("labour_day", "Tenaga kerja instalasi", "hari", 750_000),
]

REFERENCE_PLACEHOLDERS: list[tuple[str, str, str]] = [
    ("tech-minimalist", "Cold white + anodized grey", "minimalist,tech,cold-white,acrylic"),
    ("tech-minimalist", "Linear LED + matte black frame", "minimalist,led,matte-black,linear"),
    ("tech-minimalist", "Floating counter + glass display", "floating,glass,counter,premium"),
    ("fnb-industrial", "Raw plywood + exposed pipe", "industrial,wood,pipe,warm"),
    ("fnb-industrial", "Hanging bulb + chalkboard menu", "industrial,bulb,chalkboard,warm"),
    ("fnb-industrial", "Container-style steel counter", "industrial,steel,container,bold"),
    ("luxury-cosmetic", "Marble podium + gold trim", "luxury,marble,gold,podium"),
    ("luxury-cosmetic", "Soft arch + backlit shelf", "luxury,arch,backlit,soft"),
    ("luxury-cosmetic", "Velvet wall + spotlight cone", "luxury,velvet,spotlight,dramatic"),
    ("automotive", "Gloss floor + rim lighting", "automotive,gloss,rim-light,dark"),
    ("automotive", "Turntable platform + LED wall", "automotive,turntable,led-wall,tech"),
    ("automotive", "Metal grid backdrop + haze", "automotive,metal-grid,haze,moody"),
]

PALETTE = json.dumps(["#0F172A", "#1E293B", "#94A3B8", "#F8FAFC"])


async def main() -> None:
    async with AsyncSessionLocal() as db:
        created: list[str] = []

        # --- users ---
        for email, password, name, role, credits in [
            (ADMIN_EMAIL, ADMIN_PASSWORD, "Studio Admin", "admin", 999),
            (DEMO_EMAIL, DEMO_PASSWORD, "Demo User", "user", 20),
        ]:
            existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
            if existing is None:
                db.add(
                    User(
                        email=email,
                        password_hash=hash_password(password),
                        name=name,
                        role=role,
                        credits=credits,
                    )
                )
                created.append(f"user:{email}")

        # --- RAB pricing ---
        for item_key, label, unit, price in RAB_ITEMS:
            existing = (
                await db.execute(
                    select(RabPricingConfig).where(RabPricingConfig.item_key == item_key)
                )
            ).scalar_one_or_none()
            if existing is None:
                db.add(
                    RabPricingConfig(
                        item_key=item_key, label=label, unit=unit, price_per_unit=price
                    )
                )
                created.append(f"rab:{item_key}")

        # --- placeholder referensi (status pending: menunggu kurasi admin) ---
        existing_refs = (
            await db.execute(select(CuratedReference.image_url))
        ).scalars().all()
        known = set(existing_refs)
        for idx, (slug, caption, tags) in enumerate(REFERENCE_PLACEHOLDERS, start=1):
            image_url = f"https://placehold.co/1024x768/0F172A/94A3B8?text={slug}+placeholder+{idx}"
            if image_url in known:
                continue
            db.add(
                CuratedReference(
                    source_url=None,
                    image_url=image_url,
                    thumbnail_url=f"https://placehold.co/400x300/0F172A/94A3B8?text={slug}+{idx}",
                    category_slug=slug,
                    style_tags=json.dumps(tags.split(",")),
                    color_palette=PALETTE,
                    resolution="1024x768",
                    caption_text=f"PLACEHOLDER — {caption}",
                    status="pending",
                    used_for_training=False,
                )
            )
            created.append(f"ref:{slug}:{idx}")

        await db.commit()

    print(f"seed selesai. entri baru: {len(created)}")
    for c in created:
        print("  +", c)
    if not created:
        print("  (database sudah ter-seed sebelumnya — tidak ada perubahan)")


if __name__ == "__main__":
    asyncio.run(main())
