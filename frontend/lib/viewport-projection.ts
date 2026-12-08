// Proyeksi spasial 4-view multi-viewport (murni, tanpa React).
//
// Model: tiap aset punya SATU posisi booth ternormalisasi
// `SpatialPos {x, y, z}` (0..1) yang dipersist di
// `canvas_json_state.spatial_positions`. Sumbu:
//   x = kiri -> kanan booth,
//   y = elevasi di atas lantai (0 = menyentuh lantai, 1 = puncak box),
//   z = dinding belakang -> tepi depan (kedalaman).
//
// Tiap viewport memproyeksikan (x, y, z) ke koordinat stage 1024x768 lewat
// `boothRect()` yang SAMA, sehingga grid/snap/transformer/export tidak
// berubah. Arah balik (`unprojectPlacement`) memakai konvensi "sumbu yang
// tak terlihat di view ini dipertahankan dari nilai saat ini":
//   front: x + y terlihat, z dipertahankan.
//   side:  z + y terlihat, x dipertahankan.
//   top:   x + z terlihat (denah), y dipertahankan.
//   angle: oblique — drag horizontal -> x, drag vertikal -> z (elevasi y
//          dipertahankan; elevasi diedit via front/side atau Inspektor).
//
// Ukuran TIDAK diproyeksikan ulang antar elevasi (front/angle/side memakai
// w/h master apa adanya) agar semantik Kunci Skala (%) tetap konsisten;
// pengecualian: lebar side diskalakan rasio kedalaman/panjang, dan top
// memakai footprint denah (panjang x kedalaman).
import { boothRect, clamp, type BoothDims } from "./canvas";

export type ViewId = "front" | "angle" | "side" | "top";

export type ViewStatus = "ready" | "rendered";

export type ViewState = {
  status: ViewStatus;
  base_image_url: string | null;
  prompt: string;
  is_master: boolean;
  updated_at: string | null;
};

export type ViewsState = Record<ViewId, ViewState>;

export type SpatialPos = { x: number; y: number; z: number };

export type SpatialMap = Record<string, SpatialPos>;

export const VIEW_IDS: readonly ViewId[] = ["front", "angle", "side", "top"];

export const VIEW_LABELS: Record<ViewId, string> = {
  front: "Tampak Depan",
  angle: "Tampak Sudut",
  side: "Tampak Samping",
  top: "Tampak Atas",
};

export function isViewId(value: unknown): value is ViewId {
  return (
    value === "front" || value === "angle" || value === "side" || value === "top"
  );
}

/** Geser oblique view sudut: u = (x + K*z) / (1 + K). */
export const ANGLE_SHEAR_K = 0.35;
/** Angkat perspektif vertikal view sudut untuk kedalaman (fraksi tinggi box). */
export const ANGLE_DEPTH_LIFT = 0.25;

export type StageBox = { x: number; y: number; width: number; height: number };

export function stageBoxFor(booth: BoothDims): StageBox {
  const box = boothRect(booth);
  return { x: box.x, y: box.y, width: box.width, height: box.height };
}

const clamp01 = (v: number): number =>
  Number.isFinite(v) ? clamp(v, 0, 1) : 0;

export type ProjectedPoint = {
  /** Tengah horizontal (px stage). */
  cx: number;
  /** Tepi bawah item / tengah denah (px stage). */
  bottom: number;
};

/** Proyeksikan (x, y, z) -> titik jangkar stage pada satu viewport. */
export function projectSpatial(
  spatial: SpatialPos,
  view: ViewId,
  box: StageBox,
): ProjectedPoint {
  const x = clamp01(spatial.x);
  const y = clamp01(spatial.y);
  const z = clamp01(spatial.z);
  const floorY = box.y + box.height;
  switch (view) {
    case "front":
      return { cx: box.x + x * box.width, bottom: floorY - y * box.height };
    case "side":
      return { cx: box.x + z * box.width, bottom: floorY - y * box.height };
    case "top":
      return { cx: box.x + x * box.width, bottom: box.y + z * box.height };
    case "angle": {
      const u = (x + ANGLE_SHEAR_K * z) / (1 + ANGLE_SHEAR_K);
      // Belakang (z=0) duduk lebih tinggi di layar; depan (z=1) di lantai.
      const lift = ANGLE_DEPTH_LIFT * (1 - z) * box.height;
      return {
        cx: box.x + u * box.width,
        bottom: floorY - lift - y * box.height,
      };
    }
  }
}

/** Balikkan titik stage -> (x, y, z); sumbu tak terlihat dipertahankan. */
export function unprojectToSpatial(
  point: ProjectedPoint,
  view: ViewId,
  box: StageBox,
  current: SpatialPos,
): SpatialPos {
  if (!(box.width > 0) || !(box.height > 0)) return { ...current };
  const floorY = box.y + box.height;
  const held = {
    x: clamp01(current.x),
    y: clamp01(current.y),
    z: clamp01(current.z),
  };
  switch (view) {
    case "front":
      return {
        x: clamp01((point.cx - box.x) / box.width),
        y: clamp01((floorY - point.bottom) / box.height),
        z: held.z,
      };
    case "side":
      return {
        x: held.x,
        y: clamp01((floorY - point.bottom) / box.height),
        z: clamp01((point.cx - box.x) / box.width),
      };
    case "top":
      return {
        x: clamp01((point.cx - box.x) / box.width),
        y: held.y,
        z: clamp01((point.bottom - box.y) / box.height),
      };
    case "angle": {
      // Elevasi dipertahankan; vertikal layar -> kedalaman (atas = jauh),
      // lalu x dikompensasi dari geser oblique.
      const u = (point.cx - box.x) / box.width;
      const z = clamp01(
        1 -
          (floorY - point.bottom - held.y * box.height) /
            (ANGLE_DEPTH_LIFT * box.height),
      );
      const x = clamp01(u * (1 + ANGLE_SHEAR_K) - ANGLE_SHEAR_K * z);
      return { x, y: held.y, z };
    }
  }
}

export type PlacementGeom = {
  pos_x_px: number;
  pos_y_px: number;
  width_px: number;
  height_px: number;
};

/** Rasio kedalaman/panjang aset (fallback 1 bila spec tak valid). */
export function depthLengthRatio(asset?: {
  dim_length_cm: number;
  dim_width_cm: number;
} | null): number {
  const length = asset?.dim_length_cm ?? 0;
  const depth = asset?.dim_width_cm ?? 0;
  if (!(length > 0) || !(depth > 0)) return 1;
  return clamp(depth / length, 0.2, 5);
}

/** Ukuran node per viewport dari w/h master + rasio fisik aset. */
export function projectedSize(
  masterW: number,
  masterH: number,
  view: ViewId,
  ratio: number,
): { width: number; height: number } {
  const w = Math.max(8, masterW);
  const h = Math.max(8, masterH);
  if (view === "side") return { width: Math.max(8, w * ratio), height: h };
  if (view === "top") {
    // Footprint denah: panjang (X) x kedalaman (Z).
    return { width: w, height: Math.max(8, w * ratio) };
  }
  return { width: w, height: h };
}

/** Proyeksikan placement master -> geometri stage pada satu viewport. */
export function projectPlacement(
  geom: PlacementGeom,
  spatial: SpatialPos,
  view: ViewId,
  box: StageBox,
  ratio: number = 1,
): PlacementGeom {
  const { width, height } = projectedSize(
    geom.width_px,
    geom.height_px,
    view,
    ratio,
  );
  const pt = projectSpatial(spatial, view, box);
  if (view === "top") {
    return {
      pos_x_px: pt.cx - width / 2,
      pos_y_px: pt.bottom - height / 2,
      width_px: width,
      height_px: height,
    };
  }
  return {
    pos_x_px: pt.cx - width / 2,
    pos_y_px: pt.bottom - height,
    width_px: width,
    height_px: height,
  };
}

/** Geometri stage pada satu viewport -> (x, y, z) baru. */
export function spatialFromViewGeom(
  geom: PlacementGeom,
  view: ViewId,
  box: StageBox,
  current: SpatialPos,
): SpatialPos {
  const cx = geom.pos_x_px + geom.width_px / 2;
  const bottom =
    view === "top" ? geom.pos_y_px + geom.height_px / 2 : geom.pos_y_px + geom.height_px;
  return unprojectToSpatial({ cx, bottom }, view, box, current);
}

/** Inisialisasi (x, y, z) deterministik dari placement 2D master (legacy). */
export function spatialFromMasterPlacement(
  geom: PlacementGeom,
  masterView: ViewId,
  box: StageBox,
): SpatialPos {
  if (masterView === "angle" && box.width > 0 && box.height > 0) {
    // Master sudut: z default tengah; y dibaca penuh dari vertikal layar
    // (lantai -> 0, puncak box -> 1). Deterministik; view master sendiri
    // selalu memakai 2D mentah tersimpan sehingga tak ada drift.
    const cx = geom.pos_x_px + geom.width_px / 2;
    const bottom = geom.pos_y_px + geom.height_px;
    const floorY = box.y + box.height;
    const z = 0.5;
    const y = clamp01((floorY - bottom) / box.height);
    const u = (cx - box.x) / box.width;
    const x = clamp01(u * (1 + ANGLE_SHEAR_K) - ANGLE_SHEAR_K * z);
    return { x, y, z };
  }
  const seed: SpatialPos = { x: 0.5, y: 0, z: 0.5 };
  return spatialFromViewGeom(geom, masterView, box, seed);
}

// ---------------------------------------------------------------------------
// State views + spatial (cermin backend project_views.py)
// ---------------------------------------------------------------------------

export function blankViewState(): ViewState {
  return {
    status: "ready",
    base_image_url: null,
    prompt: "",
    is_master: false,
    updated_at: null,
  };
}

export function blankViewsState(): ViewsState {
  return {
    front: blankViewState(),
    angle: blankViewState(),
    side: blankViewState(),
    top: blankViewState(),
  };
}

function coerceViewState(raw: unknown): ViewState {
  const base = blankViewState();
  if (!raw || typeof raw !== "object") return base;
  const entry = raw as Record<string, unknown>;
  return {
    status: entry.status === "rendered" ? "rendered" : "ready",
    base_image_url:
      typeof entry.base_image_url === "string" && entry.base_image_url
        ? entry.base_image_url
        : null,
    prompt: typeof entry.prompt === "string" ? entry.prompt : "",
    is_master: entry.is_master === true,
    updated_at: typeof entry.updated_at === "string" ? entry.updated_at : null,
  };
}

export function coerceViewsState(raw: unknown): ViewsState {
  const views = blankViewsState();
  if (!raw || typeof raw !== "object") return views;
  const dict = raw as Record<string, unknown>;
  for (const id of VIEW_IDS) views[id] = coerceViewState(dict[id]);
  // Invarian: maksimal satu master.
  const masters = VIEW_IDS.filter((id) => views[id].is_master);
  for (const extra of masters.slice(1)) views[extra].is_master = false;
  return views;
}

function coerceSpatialPos(raw: unknown): SpatialPos | null {
  if (!raw || typeof raw !== "object") return null;
  const p = raw as Record<string, unknown>;
  if (
    typeof p.x !== "number" ||
    typeof p.y !== "number" ||
    typeof p.z !== "number"
  ) {
    return null;
  }
  return { x: clamp01(p.x), y: clamp01(p.y), z: clamp01(p.z) };
}

export function coerceSpatialMap(raw: unknown): SpatialMap {
  const map: SpatialMap = {};
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return map;
  for (const [id, pos] of Object.entries(raw as Record<string, unknown>)) {
    const coerced = coerceSpatialPos(pos);
    if (coerced) map[id] = coerced;
  }
  return map;
}

export type CanvasStateJson = {
  version: number;
  placements: unknown[];
  views?: unknown;
  spatial_positions?: unknown;
};

/** Parse blob canvas-state; sintesis legacy bila kunci `views` absen. */
export function parseCanvasStateBlob(
  raw: string | null | undefined,
  baseCanvasUrl: string | null | undefined,
): { views: ViewsState; spatial: SpatialMap } {
  let parsed: Record<string, unknown> = {};
  if (raw) {
    try {
      const decoded: unknown = JSON.parse(raw);
      if (decoded && typeof decoded === "object" && !Array.isArray(decoded)) {
        parsed = decoded as Record<string, unknown>;
      }
    } catch {
      parsed = {};
    }
  }
  let views: ViewsState;
  if ("views" in parsed) {
    views = coerceViewsState(parsed.views);
  } else if (baseCanvasUrl) {
    // Legacy: base lama -> master front rendered.
    views = blankViewsState();
    views.front = {
      ...blankViewState(),
      status: "rendered",
      base_image_url: baseCanvasUrl,
      is_master: true,
    };
  } else {
    views = blankViewsState();
  }
  return { views, spatial: coerceSpatialMap(parsed.spatial_positions) };
}

/** Susun JSON canvas-state (placements + views + spatial) untuk flush. */
export function buildCanvasStateJson(
  placements: unknown[],
  views: ViewsState,
  spatial: SpatialMap,
): string {
  const payload: CanvasStateJson = {
    version: 1,
    placements,
    views,
    spatial_positions: spatial,
  };
  return JSON.stringify(payload);
}

export function getMasterView(views: ViewsState): ViewId | null {
  for (const id of VIEW_IDS) {
    if (views[id].is_master) return id;
  }
  return null;
}

/** View rendered ber-URL valid: master dulu, lalu urutan kanonis. */
export function orderedRenderedViews(views: ViewsState): ViewId[] {
  const rendered = VIEW_IDS.filter(
    (id) => views[id].status === "rendered" && views[id].base_image_url,
  );
  const master = getMasterView(views);
  if (master && rendered.includes(master)) {
    return [master, ...rendered.filter((id) => id !== master)];
  }
  return [...rendered];
}

/** Validasi ringan geometri stage (anti-NaN sebelum tulis state). */
export function isFiniteGeom(geom: PlacementGeom): boolean {
  return (
    Number.isFinite(geom.pos_x_px) &&
    Number.isFinite(geom.pos_y_px) &&
    Number.isFinite(geom.width_px) &&
    Number.isFinite(geom.height_px)
  );
}
