"""Single source of truth kebijakan booth pameran untuk seluruh jalur ingesti.

Modul ini adalah satu-satunya definisi untuk:
  * jangkar booth wajib (MANDATORY BOOTH CORE ANCHORS),
  * query presisi per style (PRECISION_STYLE_QUERIES),
  * normalisasi kata kunci kustom (normalize_booth_keyword),
  * daftar pengecualian terpusat (BOOTH_EXCLUSION_GROUPS, frasa spesifik,
    bukan kata tunggal, agar 33 kategori resmi tetap lolos),
  * fragmen negative prompt booth (BOOTH_NEGATIVE_PROMPT_FRAGMENT).

Semua jalur (harvest 1-klik, keyword, URL ingest, upload) membaca modul ini
agar aturan referensi fokus exhibition booth / trade show pameran selalu sama.
"""
from __future__ import annotations


# --------------------------------------------------------------------------- #
# 1. Jangkar booth wajib (konteks pameran, bukan kata tunggal "booth")       #
# --------------------------------------------------------------------------- #

BOOTH_CORE_ANCHORS: tuple[str, ...] = (
    "exhibition booth",
    "trade show booth",
    "trade show exhibit stand",
    "expo booth design",
)

VENUE_CONTEXT_ANCHORS: tuple[str, ...] = (
    "convention center",
    "exhibition hall",
    "trade fair",
    "indoor expo",
    "front elevation view",
)

# Istilah konteks booth untuk normalisasi: bila salah satunya sudah ada,
# query tidak perlu suffix booth (idempoten).
_BOOTH_CONTEXT_TERMS: tuple[str, ...] = (
    "booth",
    "exhibition",
    "trade show",
    "expo",
    "stand",
    "kiosk",
    "pavilion",
)

# Suffix yang ditambahkan saat konteks booth absen (tanpa mengubah teks user).
BOOTH_QUERY_SUFFIX = "exhibition booth trade show stand"


# --------------------------------------------------------------------------- #
# 2. Query presisi per style (9 slug resmi reference_categories)              #
# --------------------------------------------------------------------------- #

PRECISION_STYLE_QUERIES: dict[str, str] = {
    "eco_wood": "wooden eco friendly exhibition booth design inside trade show hall front elevation view",
    "modern_geometric": "modern geometric corporate trade show booth stand exhibition hall front elevation view",
    "tech_futuristic": "futuristic LED technology exhibition booth trade show stand convention center front elevation view",
    "minimalist_scandi": "minimalist scandinavian exhibition booth display stand trade fair hall front elevation view",
    "luxury_boutique": "luxury VIP boutique exhibition booth stand trade show convention hall front elevation view",
    "industrial_raw": "industrial steel frame exhibition booth trade show stand indoor expo front elevation view",
    "playful_pop": "colorful pop art creative exhibition booth stand trade fair hall front elevation view",
    "cultural_ethnic": "traditional cultural pavilion exhibition booth trade show hall front elevation view",
    "modular_r8": "modular octanorm R8 system exhibition booth inline trade show stand front elevation view",
}


# --------------------------------------------------------------------------- #
# 3. Normalisasi kata kunci kustom                                           #
# --------------------------------------------------------------------------- #


def has_booth_context(keyword: str) -> bool:
    """True bila kata kunci sudah memuat konteks booth/pameran."""
    lowered = (keyword or "").strip().lower()
    if not lowered:
        return False
    return any(term in lowered for term in _BOOTH_CONTEXT_TERMS)


def normalize_booth_keyword(keyword: str) -> str:
    """Tambah suffix booth bila konteks absen; idempoten (tanpa duplikasi).

    Tidak mengubah teks asli milik user di UI — hanya dipakai saat membangun
    query ke provider.
    """
    text = (keyword or "").strip()
    if not text or has_booth_context(text):
        return text
    return f"{text} {BOOTH_QUERY_SUFFIX}"


# --------------------------------------------------------------------------- #
# 4. Daftar pengecualian terpusat (frasa spesifik, anti false-positive)      #
# --------------------------------------------------------------------------- #

BOOTH_EXCLUSION_GROUPS: dict[str, tuple[str, ...]] = {
    "residential": (
        "house", "home", "residential", "front door", "front porch", "wooden porch",
        "veranda", "patio", "balcony", "terrace", "villa", "cottage", "cabin",
        "bungalow", "tiny house", "container home", "prefab house", "modular home",
        "townhouse", "mansion", "apartment building", "suburban house",
        "pitched roof", "roof tiles", "shingles", "chimney", "garage", "driveway",
        "front yard", "backyard", "lawn", "garden path", "residential fence",
        "house number", "mailbox",
    ),
    "permanent_facade": (
        "building facade", "commercial building exterior", "office building",
        "skyscraper", "apartment facade", "storefront", "shopfront",
        "high street shop", "street view", "sidewalk", "curb", "roadside",
        "parking lot", "highway", "gas station", "hotel exterior",
        "warehouse exterior", "factory exterior", "temple", "mosque", "church",
        "heritage monument",
    ),
    "permanent_interior": (
        "living room", "bedroom", "kitchen", "bathroom", "dining room", "hallway",
        "staircase interior", "home office", "private office room",
        "meeting room", "conference room", "classroom", "hotel lobby",
        "hotel suite", "loft apartment", "restaurant dining hall",
        "permanent cafe interior", "supermarket aisle",
        "brick-and-mortar retail store",
    ),
    "wrong_booth_homonyms": (
        "phone booth", "telephone box", "red telephone booth",
        "office phone pod", "acoustic pod", "diner booth",
        "restaurant booth seating", "banquette seating", "cafe booth seat",
        "toll booth", "ticket booth", "security guard booth", "sentry box",
        "voting booth", "kissing booth", "dj booth", "recording booth",
        "vocal booth", "shower booth", "spray paint booth", "photo booth strip",
    ),
    "non_expo_events": (
        "wedding stage", "wedding arch", "pelaminan", "bridal backdrop",
        "birthday party backdrop", "balloon arch party", "concert stage",
        "music festival main stage", "runway catwalk", "church altar",
        "theater stage",
    ),
    "bad_composition": (
        "isometric view", "bird eye view", "aerial view",
        "top-down floorplan", "2d blueprint", "cad wireframe",
        "technical drawing", "floor plan diagram", "extreme side angle",
        "oblique 45 degree angle", "rear view", "back view",
        "close-up texture", "macro shot", "cropped corner", "collage",
        "split screen", "photo grid", "before and after", "moodboard",
        "brochure mockup", "infographic", "heavy text overlay",
        "watermarked stock preview", "crowded people blocking booth",
        "portrait of person", "selfie", "group photo",
        "isolated single furniture on white background",
        "empty convention hall without booth",
    ),
}

# Kata tunggal berikut SENGAJA tidak pernah masuk daftar blokir agar kategori
# resmi tetap lolos: container, cafe, coffee, mall, shop, outdoor, wood,
# car, vehicle. Semua entri di atas adalah frasa dua kata atau lebih (kecuali
# label umum rumah/gedung yang juga dicek word-boundary + konteks booth di
# gatekeeper), bukan kata tunggal kategori resmi.
_BLOCKED_SINGLE_WORDS: tuple[str, ...] = (
    "house", "home", "residential", "veranda", "patio", "balcony", "terrace",
    "villa", "cottage", "cabin", "bungalow", "townhouse", "mansion",
    "chimney", "garage", "driveway", "lawn", "mailbox", "temple", "mosque",
    "church", "kitchen", "bedroom", "bathroom", "hallway", "shingles",
    "curb", "sidewalk", "skyscraper", "storefront", "shopfront",
)


def flattened_exclusion_phrases() -> tuple[str, ...]:
    """Semua frasa pengecualian datar (6 grup)."""
    seen: list[str] = []
    for phrases in BOOTH_EXCLUSION_GROUPS.values():
        for phrase in phrases:
            if phrase not in seen:
                seen.append(phrase)
    return tuple(seen)


def is_exclusion_phrase_hit(text: str | None) -> str | None:
    """Cek word-boundary frasa pengecualian pada teks bebas (title/url).

    Mengembalikan frasa yang cocok (lowercase) atau None. Word-boundary
    memastikan kata resmi seperti "container"/"shop"/"cafe" tidak terblokir
    oleh frasa yang mengandung kata tersebut bila muncul sebagai kata
    terpisah tanpa konteks pelanggar.
    """
    if not text:
        return None
    import re

    lowered = text.lower()
    for phrase in flattened_exclusion_phrases():
        if re.search(rf"\b{re.escape(phrase)}\b", lowered):
            return phrase
    return None


# --------------------------------------------------------------------------- #
# 5. Fragmen negative prompt booth (inti per grup, deduplicated)             #
# --------------------------------------------------------------------------- #

# Inti representatif per grup (bukan seluruh ~130 frasa): cukup untuk menolak
# rumah/fasad/interior/homonim/panggung/diagram di jalur render.
_BOOTH_NEGATIVE_CORE: tuple[str, ...] = (
    # residential
    "residential house", "front porch", "front door", "villa", "cabin", "porch",
    # permanent_facade
    "building facade", "street view", "sidewalk", "office building exterior",
    # permanent_interior
    "living room interior", "permanent interior", "hotel lobby",
    # wrong_booth_homonyms
    "phone booth", "toll booth", "dj booth", "diner booth",
    # non_expo_events
    "wedding stage", "concert stage", "party backdrop",
    # bad_composition
    "isometric view", "floor plan", "blueprint", "collage",
    "isolated single furniture on white background",
)

BOOTH_NEGATIVE_PROMPT_FRAGMENT = ", ".join(_BOOTH_NEGATIVE_CORE)


def append_booth_negative(base: str | None) -> str:
    """Gabung fragmen booth ke negative prompt dengan dedup (case-insensitive).

    Idempoten: memanggil dua kali tidak menggandakan frasa.
    """
    existing_items = [item.strip() for item in (base or "").split(",") if item.strip()]
    existing_lower = {item.lower() for item in existing_items}
    for item in _BOOTH_NEGATIVE_CORE:
        if item.lower() not in existing_lower:
            existing_items.append(item)
    return ", ".join(existing_items)
