"""Generator offline 60 referensi SVG (script manual, bukan endpoint API).

CATATAN KEBIJAKAN TAMPAK DEPAN: script ini menulis langsung ke
`curated_references` dan mem-bypass gate tampak depan API. Isinya hanya
ilustrasi SVG prosedural sintetik (komposisi elevasi frontal), bukan foto
hasil unduhan. Jangan gunakan untuk impor foto nyata; impor foto wajib lewat
API harvester/upload yang tergate `check_front_view`.
"""
import os
import json
import sqlite3
import uuid
from pathlib import Path

# Paths
BASE_DIR = Path(__file__).resolve().parent.parent
STORAGE_DIR = BASE_DIR / "_storage" / "references"
DB_PATH = BASE_DIR / "booth_dev.db"

CATEGORIES = {
    "tech-minimalist": {
        "title": "Tech Minimalist",
        "bg": "#0B1120",
        "wall": "#1E293B",
        "floor": "#0F172A",
        "accent": "#38BDF8",
        "secondary": "#818CF8",
        "text": "#F8FAFC",
        "tags": ["minimalist", "cyan-led", "sleek-lines", "digital-display", "white-gloss"],
        "palettes": [
            ["#0F172A", "#1E293B", "#38BDF8", "#F8FAFC", "#0284C7"],
            ["#090D16", "#172554", "#60A5FA", "#EFF6FF", "#1D4ED8"],
            ["#020617", "#1E1B4B", "#A855F7", "#FAF5FF", "#7E22CE"],
        ]
    },
    "fnb-industrial": {
        "title": "F&B Industrial",
        "bg": "#1C1917",
        "wall": "#292524",
        "floor": "#44403C",
        "accent": "#F59E0B",
        "secondary": "#D97706",
        "text": "#FEF3C7",
        "tags": ["industrial", "warm-wood", "amber-glow", "coffeebar-concept", "metal-beams"],
        "palettes": [
            ["#1C1917", "#44403C", "#F59E0B", "#FEF3C7", "#78350F"],
            ["#18181B", "#3F3F46", "#EAB308", "#FEF08A", "#854D0E"],
            ["#271C19", "#573A2E", "#FB923C", "#FFEDD5", "#9A3412"],
        ]
    },
    "luxury-cosmetic": {
        "title": "Luxury Cosmetic",
        "bg": "#1A0F1A",
        "wall": "#2A1828",
        "floor": "#3B2137",
        "accent": "#F472B6",
        "secondary": "#FB7185",
        "text": "#FCE7F3",
        "tags": ["luxury", "rose-gold", "marble-accent", "curved-arch", "soft-illumination"],
        "palettes": [
            ["#1A0F1A", "#3B2137", "#F472B6", "#FCE7F3", "#9D174D"],
            ["#111827", "#1F2937", "#F43F5E", "#FFE4E6", "#BE123C"],
            ["#28101E", "#4C1D3D", "#E879F9", "#FDF4FF", "#A21CAF"],
        ]
    },
    "automotive": {
        "title": "Automotive",
        "bg": "#09090B",
        "wall": "#18181B",
        "floor": "#27272A",
        "accent": "#EF4444",
        "secondary": "#F97316",
        "text": "#FAFAFA",
        "tags": ["automotive", "carbon-finish", "metallic-red", "podium-stage", "dynamic-spotlights"],
        "palettes": [
            ["#09090B", "#27272A", "#EF4444", "#FAFAFA", "#991B1B"],
            ["#050505", "#1C1917", "#F97316", "#FFF7ED", "#C2410C"],
            ["#090D16", "#1E293B", "#3B82F6", "#EFF6FF", "#1D4ED8"],
        ]
    }
}

def generate_svg(cat_slug: str, idx: int, info: dict) -> str:
    palette = info["palettes"][(idx - 1) % len(info["palettes"])]
    bg_col = palette[0]
    wall_col = palette[1]
    accent_col = palette[2]
    text_col = palette[3]
    secondary_col = palette[4]
    
    title = f"{info['title']} Booth Ref #{idx:02d}"
    
    # Generate variations in shapes based on index
    arch_type = idx % 3  # 0: straight, 1: curved arch, 2: split wall
    counter_x = 240 + (idx * 7) % 80
    
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 600" width="800" height="600">
  <defs>
    <linearGradient id="bg-grad-{cat_slug}-{idx}" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{bg_col}" />
      <stop offset="100%" stop-color="#000000" />
    </linearGradient>
    <linearGradient id="wall-grad-{cat_slug}-{idx}" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="{wall_col}" />
      <stop offset="100%" stop-color="{bg_col}" />
    </linearGradient>
    <linearGradient id="accent-grad-{cat_slug}-{idx}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{accent_col}" />
      <stop offset="100%" stop-color="{secondary_col}" />
    </linearGradient>
    <filter id="glow-{cat_slug}-{idx}" x="-20%" y="-20%" width="140%" height="140%">
      <feGaussianBlur stdDeviation="8" result="blur" />
      <feComposite in="SourceGraphic" in2="blur" operator="over" />
    </filter>
  </defs>

  <!-- Background -->
  <rect width="800" height="600" fill="url(#bg-grad-{cat_slug}-{idx})" />

  <!-- Floor Perspective Grid -->
  <polygon points="100,380 700,380 780,580 20,580" fill="{wall_col}" opacity="0.6" />
  <line x1="100" y1="380" x2="20" y2="580" stroke="{accent_col}" stroke-width="2" opacity="0.4" />
  <line x1="700" y1="380" x2="780" y2="580" stroke="{accent_col}" stroke-width="2" opacity="0.4" />
  <line x1="200" y1="380" x2="170" y2="580" stroke="{accent_col}" stroke-width="1" opacity="0.2" />
  <line x1="600" y1="380" x2="630" y2="580" stroke="{accent_col}" stroke-width="1" opacity="0.2" />
  <line x1="50" y1="480" x2="750" y2="480" stroke="{accent_col}" stroke-width="1" opacity="0.2" />

  <!-- Back Wall Structure -->
'''

    if arch_type == 1:
        svg += f'''
  <path d="M 160 380 L 160 180 Q 400 100 640 180 L 640 380 Z" fill="url(#wall-grad-{cat_slug}-{idx})" stroke="{accent_col}" stroke-width="3" />
  <path d="M 200 380 L 200 200 Q 400 130 600 200 L 600 380 Z" fill="{bg_col}" opacity="0.7" />
'''
    elif arch_type == 2:
        svg += f'''
  <rect x="150" y="140" width="220" height="240" rx="8" fill="url(#wall-grad-{cat_slug}-{idx})" stroke="{accent_col}" stroke-width="2" />
  <rect x="430" y="140" width="220" height="240" rx="8" fill="url(#wall-grad-{cat_slug}-{idx})" stroke="{accent_col}" stroke-width="2" />
  <rect x="350" y="100" width="100" height="280" rx="4" fill="url(#accent-grad-{cat_slug}-{idx})" opacity="0.9" filter="url(#glow-{cat_slug}-{idx})" />
'''
    else:
        svg += f'''
  <rect x="140" y="120" width="520" height="260" rx="12" fill="url(#wall-grad-{cat_slug}-{idx})" stroke="{accent_col}" stroke-width="2" />
  <rect x="180" y="150" width="440" height="160" rx="6" fill="{bg_col}" opacity="0.8" />
  <line x1="140" y1="120" x2="660" y2="120" stroke="{accent_col}" stroke-width="6" filter="url(#glow-{cat_slug}-{idx})" />
'''

    # Center Screen / Logo Banner
    svg += f'''
  <!-- Display Screen / Banner -->
  <rect x="280" y="170" width="240" height="120" rx="6" fill="#000000" stroke="{accent_col}" stroke-width="2" />
  <text x="400" y="225" font-family="sans-serif" font-size="16" font-weight="bold" fill="{text_col}" text-anchor="middle">{info['title'].upper()}</text>
  <text x="400" y="250" font-family="monospace" font-size="12" fill="{accent_col}" text-anchor="middle">CONCEPT BOOTH #{idx:02d}</text>

  <!-- Counter / Desk Front -->
  <polygon points="{counter_x},{450} {counter_x+320},{450} {counter_x+300},{520} {counter_x+20},{520}" fill="url(#accent-grad-{cat_slug}-{idx})" stroke="{text_col}" stroke-width="1.5" />
  <rect x="{counter_x+20}" y="440" width="280" height="12" rx="3" fill="{text_col}" />

  <!-- Accent Lights / Pillars -->
  <circle cx="160" cy="380" r="8" fill="{accent_col}" filter="url(#glow-{cat_slug}-{idx})" />
  <circle cx="640" cy="380" r="8" fill="{accent_col}" filter="url(#glow-{cat_slug}-{idx})" />

  <!-- Badge / Info -->
  <rect x="24" y="24" width="220" height="36" rx="6" fill="{bg_col}" opacity="0.85" stroke="{accent_col}" stroke-width="1" />
  <text x="36" y="47" font-family="sans-serif" font-size="13" font-weight="600" fill="{text_col}">{title}</text>
</svg>'''
    return svg

def seed():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    # Clear old curated_references or sync
    cur.execute("DELETE FROM curated_references")

    inserted = 0
    for cat_slug, cat_info in CATEGORIES.items():
        cat_dir = STORAGE_DIR / cat_slug
        cat_dir.mkdir(parents=True, exist_ok=True)

        for i in range(1, 16):
            filename = f"ref_{cat_slug}_{i:02d}.svg"
            file_path = cat_dir / filename
            svg_content = generate_svg(cat_slug, i, cat_info)
            file_path.write_text(svg_content, encoding="utf-8")

            # Local media URL served by FastAPI at /media/references/<cat_slug>/<filename>
            media_url = f"/media/references/{cat_slug}/{filename}"
            
            ref_id = str(uuid.uuid4())
            palette = cat_info["palettes"][(i - 1) % len(cat_info["palettes"])]
            tags = cat_info["tags"] + [f"style-{i}"]
            caption = f"{cat_info['title']} Exhibition Booth #{i:02d} - Premium Stand Design"

            cur.execute("""
                INSERT INTO curated_references (
                    id, source_url, image_url, thumbnail_url, category_slug,
                    style_tags, color_palette, resolution, caption_text,
                    status, used_for_training, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, DATETIME('now'))
            """, (
                ref_id,
                f"local://references/{cat_slug}/{filename}",
                media_url,
                media_url,
                cat_slug,
                json.dumps(tags),
                json.dumps(palette),
                "1920x1080",
                caption,
                "approved",
                1 if i % 4 == 0 else 0
            ))
            inserted += 1

    conn.commit()

    # Check database count
    cur.execute("SELECT count(*), status, category_slug FROM curated_references GROUP BY status, category_slug")
    rows = cur.fetchall()
    print("Database seeding completed successfully!")
    print(f"Total inserted: {inserted}")
    for r in rows:
        print(f"  Category: {r[2]} | Status: {r[1]} | Count: {r[0]}")

    conn.close()

if __name__ == "__main__":
    seed()
