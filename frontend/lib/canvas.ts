/** Geometri kanvas presisi — sumber tunggal untuk stage, inspector, dan ekspor.
 *
 * Virtual stage tetap 1024x768 supaya koordinat piksel yang disimpan di DB
 * (pos_x_px, pos_y_px) konsisten di semua ukuran layar. Stage di-scale secara
 * visual oleh CSS/Konva, bukan dengan mengubah koordinat.
 */

export const STAGE_W = 1024;
export const STAGE_H = 768;
/** Lebar area kerja efektif untuk merepresentasikan booth_width_cm. */
export const EFFECTIVE_BOOTH_W = 860;
/** Jarak tepi kiri-kanan stage ke area kerja. */
export const BOOTH_MARGIN_X = (STAGE_W - EFFECTIVE_BOOTH_W) / 2;
export const MIN_ASSET_PX = 24;
export const MAJOR_GRID_CM = 100;
export const MINOR_GRID_CM = 10;

export type BoothDims = {
  booth_width_cm: number;
  booth_length_cm: number;
  booth_height_cm: number;
  booth_type: string;
};

export type PlacementLike = {
  id: string;
  asset_id: string;
  pos_x_px: number;
  pos_y_px: number;
  width_px: number;
  height_px: number;
  scale_ratio: number;
  rotation_deg: number;
  z_index: number;
  flip_x: boolean;
  is_locked: boolean;
};

export type AssetDims = {
  dim_length_cm: number;
  dim_width_cm: number;
  dim_height_cm: number;
};

/** px per cm berdasarkan lebar booth (spec: 860 / booth_width_cm). */
export function pxPerCm(booth: BoothDims): number {
  const w = booth.booth_width_cm > 0 ? booth.booth_width_cm : 300;
  return EFFECTIVE_BOOTH_W / w;
}

/** Kotak area booth di dalam stage (sudah termasuk offset tengah). */
export function boothRect(booth: BoothDims) {
  const scale = pxPerCm(booth);
  const width = EFFECTIVE_BOOTH_W;
  const height = Math.min(STAGE_H - 40, booth.booth_length_cm * scale);
  return {
    x: BOOTH_MARGIN_X,
    y: (STAGE_H - height) / 2,
    width,
    height,
  };
}

/** Ukuran awal aset saat ditempatkan: skala nyata, minimum 24 px. */
export function initialSize(asset: AssetDims, booth: BoothDims, imgAspect?: number) {
  const scale = pxPerCm(booth);
  const width = Math.max(MIN_ASSET_PX, asset.dim_length_cm * scale);
  let height = Math.max(MIN_ASSET_PX, asset.dim_height_cm * scale);
  if (imgAspect && imgAspect > 0) {
    // Jaga proporsi visual gambar bila aset tidak punya tinggi fisik masuk akal.
    height = Math.max(MIN_ASSET_PX, width / imgAspect);
  }
  return { width, height };
}

export function pxToCm(px: number, booth: BoothDims): number {
  return px / pxPerCm(booth);
}

export function cmToPx(cm: number, booth: BoothDims): number {
  return cm * pxPerCm(booth);
}

export function clamp(v: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, v));
}

export type FitRect = { x: number; y: number; width: number; height: number };

/** Muat gambar ke dalam kotak secara `contain`: jaga aspek, pusatkan (letterbox).
 *
 * Dipakai agar base kanvas hasil generate (umumnya 16:9) tidak ter-stretch
 * saat digambar di area booth (mis. 860x728). Dimensi gambar tidak valid
 * (<= 0) fallback aman ke seluruh kotak — perilaku persis seperti sebelumnya.
 */
export function containRect(
  imgW: number,
  imgH: number,
  box: FitRect,
): FitRect {
  if (!Number.isFinite(imgW) || !Number.isFinite(imgH) || imgW <= 0 || imgH <= 0) {
    return { ...box };
  }
  const scale = Math.min(box.width / imgW, box.height / imgH);
  const width = imgW * scale;
  const height = imgH * scale;
  return {
    x: box.x + (box.width - width) / 2,
    y: box.y + (box.height - height) / 2,
    width,
    height,
  };
}

/** Urutan layer: z_index menaik (yang paling atas digambar terakhir). */
export function sortByZ<T extends { z_index: number }>(items: T[]): T[] {
  return [...items].sort((a, b) => a.z_index - b.z_index);
}

export function nextTopZ(placements: { z_index: number }[]): number {
  return placements.reduce((max, p) => Math.max(max, p.z_index), 0) + 1;
}

/** Normalisasi z_index menjadi 1..n mengikuti urutan array saat ini. */
export function renormalizeZ<T extends { z_index: number }>(items: T[]): T[] {
  return items.map((item, index) => ({ ...item, z_index: index + 1 }));
}

export type LayerAction = "front" | "forward" | "backward" | "back";

/** Ubah urutan layer untuk targetId tanpa memutasi array input. */
export function reorderLayer<
  T extends { id: string; z_index: number; is_locked?: boolean },
>(items: T[], targetId: string, action: LayerAction): T[] {
  const ordered = sortByZ(items);
  const index = ordered.findIndex((item) => item.id === targetId);
  if (index < 0 || ordered[index].is_locked) {
    return items.slice();
  }

  if (action === "front") {
    if (index === ordered.length - 1) return items.slice();
    const [target] = ordered.splice(index, 1);
    ordered.push(target);
  } else if (action === "back") {
    if (index === 0) return items.slice();
    const [target] = ordered.splice(index, 1);
    ordered.unshift(target);
  } else if (action === "forward") {
    if (index >= ordered.length - 1) return items.slice();
    const tmp = ordered[index + 1];
    ordered[index + 1] = ordered[index];
    ordered[index] = tmp;
  } else {
    if (index <= 0) return items.slice();
    const tmp = ordered[index - 1];
    ordered[index - 1] = ordered[index];
    ordered[index] = tmp;
  }

  return renormalizeZ(ordered);
}

export const LIGHTING_PRESETS = [
  { value: "expo_bright", label: "Expo Bright" },
  { value: "warm_gallery", label: "Warm Gallery" },
  { value: "dramatic_spot", label: "Dramatic Spot" },
  { value: "cool_tech", label: "Cool Tech" },
  { value: "natural_day", label: "Natural Day" },
  { value: "expo_daylight", label: "Expo Daylight" },
  { value: "warm_boutique", label: "Warm Boutique" },
  { value: "dramatic_spotlight", label: "Dramatic Spotlight" },
  { value: "neon_futuristic", label: "Neon Futuristic" },
] as const;

/** Warna ambient per preset — dipakai BackgroundLayer kanvas. */
export const LIGHTING_BG: Record<string, { floor: string; wall: string; glow: string }> = {
  expo_bright: { floor: "#1b2532", wall: "#243040", glow: "#38bdf8" },
  warm_gallery: { floor: "#2a2119", wall: "#372a20", glow: "#f59e0b" },
  dramatic_spot: { floor: "#0f1115", wall: "#171a21", glow: "#a78bfa" },
  cool_tech: { floor: "#101c22", wall: "#14262e", glow: "#22d3ee" },
  natural_day: { floor: "#1f2328", wall: "#2b3138", glow: "#e2e8f0" },
  expo_daylight: { floor: "#243044", wall: "#2f3f55", glow: "#f8fafc" },
  warm_boutique: { floor: "#2b2118", wall: "#3d2d20", glow: "#fbbf24" },
  dramatic_spotlight: { floor: "#0c0e12", wall: "#16181e", glow: "#c4b5fd" },
  neon_futuristic: { floor: "#070b14", wall: "#0d1526", glow: "#22d3ee" },
};

/** Sisi yang terbuka (tidak berdinding) per tipe bukaan — dipakai BackgroundLayer. */
export const OPEN_SIDES: Record<string, Array<"top" | "bottom" | "left" | "right">> = {
  inline: ["bottom"],
  corner: ["bottom", "right"],
  peninsula: ["bottom", "left", "right"],
  island: ["top", "bottom", "left", "right"],
};

export function openSidesOf(boothType: string): Array<"top" | "bottom" | "left" | "right"> {
  return OPEN_SIDES[boothType] ?? OPEN_SIDES.inline;
}
