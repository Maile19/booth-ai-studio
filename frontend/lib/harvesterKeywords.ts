/**
 * Taksonomi kata kunci internasional untuk Custom Keyword Harvester.
 *
 * Semua kata kunci dalam bahasa Inggris dan dirancang agar pencarian
 * mengembalikan booth pameran komersial (bukan bangunan residensial).
 * Dipakai oleh picker interaktif di ReferenceHarvesterPanel.
 */

export type HarvestKeywordCategoryId =
  | "layout"
  | "structure"
  | "style"
  | "industry"
  | "lighting"
  | "materials"
  | "framing";

export type HarvestKeywordCategory = {
  id: HarvestKeywordCategoryId;
  /** Label UI dalam Bahasa Indonesia. */
  label: string;
  keywords: readonly string[];
};

export const HARVEST_KEYWORD_CATEGORIES: readonly HarvestKeywordCategory[] = [
  {
    id: "layout",
    label: "Tipe & Tata Letak",
    keywords: [
      "exhibition booth",
      "trade show booth",
      "inline exhibition booth",
      "corner exhibition booth",
      "peninsula booth",
      "island exhibition booth",
      "double decker booth",
      "pop-up retail kiosk",
      "mall promotional kiosk",
      "pavilion exhibition stand",
    ],
  },
  {
    id: "structure",
    label: "Struktur & Arsitektur",
    keywords: [
      "modular exhibition stand",
      "custom carpentry booth",
      "truss system booth",
      "container conversion booth",
      "curved arch booth",
      "cantilever canopy booth",
      "hanging banner rigging",
      "open concept booth",
      "semi-enclosed booth",
    ],
  },
  {
    id: "style",
    label: "Gaya Desain",
    keywords: [
      "minimalist exhibition booth",
      "futuristic tech booth",
      "luxury boutique booth",
      "industrial raw booth",
      "modern corporate booth",
      "eco-friendly sustainable booth",
      "scandinavian wood booth",
      "pop-art creative booth",
      "cyberpunk neon booth",
      "cultural heritage pavilion",
    ],
  },
  {
    id: "industry",
    label: "Industri & Sektor",
    keywords: [
      "automotive exhibition booth",
      "beauty cosmetics booth",
      "tech electronics booth",
      "food and beverage kiosk",
      "fashion retail pop-up",
      "real estate property booth",
      "healthcare pharma booth",
      "gaming esports booth",
      "coffee bar booth",
    ],
  },
  {
    id: "lighting",
    label: "Pencahayaan & Teknologi",
    keywords: [
      "LED video wall booth",
      "backlit lightbox display",
      "neon accent lighting",
      "warm spotlighting booth",
      "dramatic dark lighting",
      "bright white expo lighting",
      "interactive digital kiosk",
      "hologram display booth",
    ],
  },
  {
    id: "materials",
    label: "Material & Finishing",
    keywords: [
      "natural wood slat booth",
      "exposed steel frame",
      "tempered glass showcase",
      "living green wall booth",
      "glossy acrylic counter",
      "matte black finish",
      "brushed metal accent",
      "fabric tension wall",
    ],
  },
  {
    id: "framing",
    label: "Sudut & Framing",
    keywords: [
      "front view",
      "side view",
      "three-quarter view",
      "angled corner view",
      "corner perspective",
      "eye-level angle",
      "full booth perspective",
      "symmetrical facade",
    ],
  },
] as const;

/** Semua kata kunci datar (tanpa duplikasi) untuk lookup cepat. */
export const ALL_HARVEST_KEYWORDS: readonly string[] = HARVEST_KEYWORD_CATEGORIES.flatMap(
  (category) => category.keywords,
);

/** Separator yang diakui sama seperti parser textarea harvester. */
const KEYWORD_SEPARATOR = /[\n,;]/;

/** Pecah nilai textarea menjadi daftar kata kunci yang dibersihkan. */
export function splitKeywords(value: string): string[] {
  return value
    .split(KEYWORD_SEPARATOR)
    .map((part) => part.trim())
    .filter(Boolean);
}

/** Hitung kata kunci yang terdaftar tanpa duplikasi (case-insensitive). */
export function countKeywords(value: string): number {
  const seen = new Set(splitKeywords(value).map((keyword) => keyword.toLowerCase()));
  return seen.size;
}

/** Cek apakah kata kunci sudah ada dalam nilai textarea (case-insensitive). */
export function hasKeyword(value: string, keyword: string): boolean {
  const wanted = keyword.trim().toLowerCase();
  if (!wanted) return false;
  return splitKeywords(value).some((part) => part.toLowerCase() === wanted);
}

/**
 * Toggle kata kunci dalam nilai textarea.
 *
 * - Ada (case-insensitive): hapus kemunculannya, sisipkan dengan ", ".
 * - Belum ada: tambahkan di akhir dengan ", " tanpa koma duplikat.
 */
export function toggleKeyword(value: string, keyword: string): string {
  const wanted = keyword.trim();
  if (!wanted) return value;
  const wantedLower = wanted.toLowerCase();
  const parts = splitKeywords(value);
  if (parts.some((part) => part.toLowerCase() === wantedLower)) {
    return parts.filter((part) => part.toLowerCase() !== wantedLower).join(", ");
  }
  return [...parts, wanted].join(", ");
}
