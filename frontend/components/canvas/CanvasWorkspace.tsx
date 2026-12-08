"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  apiGet,
  apiGetReference,
  apiSend,
  exportProjectPdf,
  getCanvasState,
  renderProjectView,
  resolveBaseCanvasUrl,
  updateProjectLighting,
  type Asset,
  type LightingPreset,
  type Placement,
  type ProjectDetail,
  type Reference,
} from "@/lib/api";
import {
  MINOR_GRID_CM,
  SCALE_LOCK_MAX,
  SCALE_LOCK_MIN,
  STAGE_H,
  STAGE_W,
  alphaTrimBox,
  boothRect,
  clamp,
  containRect,
  nextTopZ,
  perspectiveFactorAtY,
  pxPerCm,
  reorderLayer,
  sortByZ,
  trueNodeSize,
  visualPxPerCm,
  type LayerAction,
  type PlacementLike,
  type TrimBox,
} from "@/lib/canvas";
import { AIRenderStudioPanel } from "../AIRenderStudioPanel";
import { ReferenceSelectorModal, type ReferenceItem } from "@/components/ReferenceSelectorModal";
import { ReadyToRenderPanel } from "@/components/canvas/ReadyToRenderPanel";
import { ViewRenderControls } from "@/components/canvas/ViewRenderControls";
import { ViewportTabs } from "@/components/canvas/ViewportTabs";
import {
  buildCanvasStateJson,
  coerceViewsState,
  depthLengthRatio,
  getMasterView,
  orderedRenderedViews,
  parseCanvasStateBlob,
  projectPlacement,
  projectSpatial,
  spatialFromMasterPlacement,
  spatialFromViewGeom,
  stageBoxFor,
  unprojectToSpatial,
  type SpatialMap,
  type SpatialPos,
  type ViewId,
  type ViewsState,
} from "@/lib/viewport-projection";
import { dataUrlToBlob, downloadDataUrl, type ExportMaps } from "@/lib/canvas-export";
import type { AssetInfo, StageHandle } from "@/components/canvas/KonvaStage";
import { LightingPanel } from "@/components/canvas/LightingPanel";
import MetallicButton from "@/components/ui/button-metallic";
import { useLoadingWhile } from "@/lib/loading";

const KonvaStage = dynamic(() => import("@/components/canvas/KonvaStage"), {
  ssr: false,
  loading: () => (
    <div className="flex h-[520px] items-center justify-center rounded-xl border border-slate-800 bg-slate-950 text-xs uppercase tracking-widest text-slate-500">
      memuat kanvas…
    </div>
  ),
});

type Props = {
  project: ProjectDetail;
  assets: Asset[];
  initialPlacements: Placement[];
  isAdmin?: boolean;
};

type SaveState = "idle" | "dirty" | "saving" | "saved" | "error";

const NUDGE_STEPS = [1, 2, 10] as const;

const toReferenceItem = (ref: Reference): ReferenceItem => ({
  id: ref.id,
  source_url: ref.source_url ?? "",
  image_url: ref.image_url,
  thumbnail_url: ref.thumbnail_url ?? ref.image_url,
  category_slug: ref.category_slug,
  style_tags: ref.style_tags ?? [],
  color_palette: ref.color_palette ?? [],
  resolution: ref.resolution ?? "",
  caption_text: ref.caption_text ?? "",
  status: ref.status,
  category_slugs: ref.category_slugs ?? [],
  primary_style_slug: ref.primary_style_slug ?? null,
  lighting_profile: ref.lighting_profile ?? null,
  prompt_blueprint: ref.prompt_blueprint ?? null,
  quality_score: ref.quality_score ?? null,
});

const STYLE_LABELS: Record<string, string> = {
  eco_wood: "Eco-Wood / Natural",
  modern_geometric: "Modern Geometric",
  tech_futuristic: "Tech & Futuristic",
  minimalist_scandi: "Minimalist / Scandinavian",
  luxury_boutique: "Luxury / VIP Boutique",
  industrial_raw: "Industrial / Urban",
  playful_pop: "Pop-Art / Playful",
  cultural_ethnic: "Traditional / Cultural",
  modular_r8: "Standard Modular R8",
};

const SYNCABLE_LIGHTING: Record<string, string> = {
  expo_daylight: "expo_daylight",
  warm_boutique: "warm_boutique",
  dramatic_spotlight: "dramatic_spotlight",
  neon_futuristic: "neon_futuristic",
};

type InspectorPanelProps = {
  placementsCount: number;
  selected: PlacementLike | null;
  selectedAsset?: Asset;
  trim: TrimBox | null;
  trimAspect: number | null;
  pxPerCmVisual: number;
  gridScale: number;
  histVer: number;
  nudgeStep: number;
  onClose: () => void;
  onUpdate: (
    id: string,
    patch: Partial<PlacementLike>,
    opts?: { history?: boolean; save?: boolean },
  ) => void;
  onNudge: (dx: number, dy: number, step: number) => void;
  onSetNudgeStep: (step: (typeof NUDGE_STEPS)[number]) => void;
  onChangeLayer: (dir: LayerAction) => void;
  onToggleFlip: () => void;
  onDuplicate: (id: string) => void;
  onRemove: (id: string) => void;
  onResetScale: () => void;
};

/** Isi panel Inspektor — di-mount docked (lg) atau inline di bawah kanvas (<lg).
 *
 * Murni presentasional + callback; semua state tetap milik CanvasWorkspace
 * sehingga kedua mount point berperilaku identik tanpa duplikasi logika.
 */
function InspectorPanel({
  placementsCount,
  selected,
  selectedAsset,
  trim,
  trimAspect,
  pxPerCmVisual,
  gridScale,
  histVer,
  nudgeStep,
  onClose,
  onUpdate,
  onNudge,
  onSetNudgeStep,
  onChangeLayer,
  onToggleFlip,
  onDuplicate,
  onRemove,
  onResetScale,
}: InspectorPanelProps) {
  return (
    <>
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-[11px] uppercase tracking-widest text-slate-400">Inspector</h2>
        <span className="font-mono text-[10px] text-slate-500">
          {placementsCount} item · {selected ? `z${selected.z_index}` : "—"}
        </span>
        <MetallicButton
          type="button"
          size="icon"
          onClick={onClose}
          aria-label="Tutup Inspektor"
        >
          ✕
        </MetallicButton>
      </div>

      {!selected && (
        <p className="text-xs leading-relaxed text-slate-400">
          Pilih item di kanvas untuk mengubah posisi presisi, rotasi, layer, dan kunci.
          <br />
          <span className="text-slate-500">
            Shortcut: Arrow = 1px · Alt+Arrow = 2px · Shift+Arrow = 10px · Esc = batal pilih.
          </span>
        </p>
      )}

      {selected && (
        <>
          <div>
            <p className="truncate text-sm font-medium text-slate-100">
              {selectedAsset?.name ?? "Aset"}
            </p>
            <p className="font-mono text-[11px] text-slate-500">
              {fmt(selectedAsset?.dim_length_cm)} × {fmt(selectedAsset?.dim_width_cm)} ×{" "}
              {fmt(selectedAsset?.dim_height_cm)} cm · {(selected.scale_ratio * 100).toFixed(0)}%
            </p>
          </div>

          {(() => {
            if (!selectedAsset) return null;
            const t = trueNodeSize(
              {
                dim_length_cm: selectedAsset.dim_length_cm,
                dim_width_cm: selectedAsset.dim_width_cm,
                dim_height_cm: selectedAsset.dim_height_cm,
              },
              pxPerCmVisual,
              trim,
              trimAspect,
            );
            const pct = selected.width_px / Math.max(1, t.width);
            const outOfBand = pct < SCALE_LOCK_MIN || pct > SCALE_LOCK_MAX;
            const visHcm =
              (selected.height_px * (trim?.hRatio ?? 1)) / Math.max(0.05, pxPerCmVisual);
            return (
              <div className="rounded-2xl border border-white/10 bg-white/[0.02] p-3">
                <p className="font-mono text-[11px] text-slate-400">
                  Visual sejati: {Math.round(t.width)}×{Math.round(t.height)} px ·{" "}
                  {visHcm.toFixed(0)} cm tinggi terlihat · {(pct * 100).toFixed(0)}%
                </p>
                {outOfBand && (
                  <p className="mt-1.5 rounded-xl border border-amber-300/25 bg-amber-400/10 px-2.5 py-1.5 text-[10px] font-semibold leading-relaxed text-amber-100">
                    Di luar skala riil ({(pct * 100).toFixed(0)}% — toleransi 85%–115%)
                  </p>
                )}
                <MetallicButton
                  type="button"
                  size="sm"
                  disabled={selected.is_locked}
                  onClick={() => void onResetScale()}
                  className="mt-2 w-full"
                >
                  Reset Skala Asli (100%)
                </MetallicButton>
              </div>
            );
          })()}

          <div className="grid grid-cols-2 gap-2">
            {(
              [
                ["X (px)", "pos_x_px"],
                ["Y (px)", "pos_y_px"],
                ["Width (px)", "width_px"],
                ["Height (px)", "height_px"],
                ["Scale", "scale_ratio"],
                ["Rotation (°)", "rotation_deg"],
              ] as const
            ).map(([label, key]) => (
              <label key={key} className="flex flex-col gap-1">
                <span className="text-[11px] uppercase tracking-wide text-slate-300">{label}</span>
                <input
                  type="number"
                  step={key === "scale_ratio" ? 0.01 : 1}
                  disabled={selected.is_locked}
                  value={round2(selected[key])}
                  onChange={(e) => {
                    const value = Number(e.target.value);
                    if (Number.isNaN(value)) return;
                    onUpdate(selected.id, { [key]: value } as Partial<PlacementLike>, { history: true });
                  }}
                  className="rounded-xl border border-slate-700 bg-slate-950 px-2 py-1.5 font-mono text-xs text-slate-100 outline-none focus:border-sky-600 disabled:opacity-50 transition"
                />
              </label>
            ))}
          </div>

          <div className="mt-1">
            <p className="mb-1 text-[10px] uppercase tracking-wider text-slate-400">
              Micro-nudge
            </p>
            <div className="flex items-center gap-2">
              <div className="grid grid-cols-3 gap-1">
                {NUDGE_STEPS.map((step) => (
                  <MetallicButton
                    key={step}
                    type="button"
                    size="sm"
                    onClick={() => onSetNudgeStep(step)}
                    aria-pressed={nudgeStep === step}
                    paused={nudgeStep !== step}
                    className={nudgeStep === step ? undefined : "opacity-60"}
                  >
                    {step}px
                  </MetallicButton>
                ))}
                <MetallicButton
                  type="button"
                  size="icon"
                  disabled={selected.is_locked}
                  onClick={() => onNudge(0, -1, nudgeStep)}
                  className="col-start-2"
                  aria-label="Geser ke atas"
                >
                  ↑
                </MetallicButton>
                <MetallicButton
                  type="button"
                  size="icon"
                  disabled={selected.is_locked}
                  onClick={() => onNudge(-1, 0, nudgeStep)}
                  aria-label="Geser ke kiri"
                >
                  ←
                </MetallicButton>
                <MetallicButton
                  type="button"
                  size="icon"
                  disabled={selected.is_locked}
                  onClick={() => onNudge(0, 1, nudgeStep)}
                  aria-label="Geser ke bawah"
                >
                  ↓
                </MetallicButton>
                <MetallicButton
                  type="button"
                  size="icon"
                  disabled={selected.is_locked}
                  onClick={() => onNudge(1, 0, nudgeStep)}
                  aria-label="Geser ke kanan"
                >
                  →
                </MetallicButton>
              </div>
              <p className="text-[10px] leading-tight text-slate-500">
                step {nudgeStep}px
                <br />
                {selected.pos_x_px.toFixed(1)}, {selected.pos_y_px.toFixed(1)}
              </p>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-1.5">
            <MetallicButton
              type="button"
              size="sm"
              disabled={selected.is_locked}
              onClick={() => onChangeLayer("front")}
            >
              Bring to Front
            </MetallicButton>
            <MetallicButton
              type="button"
              size="sm"
              disabled={selected.is_locked}
              onClick={() => onChangeLayer("forward")}
            >
              Bring Forward
            </MetallicButton>
            <MetallicButton
              type="button"
              size="sm"
              disabled={selected.is_locked}
              onClick={() => onChangeLayer("backward")}
            >
              Send Backward
            </MetallicButton>
            <MetallicButton
              type="button"
              size="sm"
              disabled={selected.is_locked}
              onClick={() => onChangeLayer("back")}
            >
              Send to Back
            </MetallicButton>
          </div>

          <div className="grid grid-cols-2 gap-1.5">
            <MetallicButton
              type="button"
              size="sm"
              disabled={selected.is_locked}
              onClick={onToggleFlip}
            >
              {selected.flip_x ? "Unflip" : "Flip Horizontal"}
            </MetallicButton>
            <MetallicButton
              type="button"
              size="sm"
              onClick={() => onUpdate(selected.id, { is_locked: !selected.is_locked }, { history: true })}
              aria-pressed={selected.is_locked}
            >
              {selected.is_locked ? "🔒 Terkunci" : "Lock Position"}
            </MetallicButton>
            <MetallicButton type="button" size="sm" onClick={() => void onDuplicate(selected.id)}>
              Duplikat
            </MetallicButton>
            <MetallicButton
              type="button"
              size="sm"
              disabled={selected.is_locked}
              onClick={() => void onRemove(selected.id)}
              className="text-red-200"
            >
              Hapus
            </MetallicButton>
          </div>
        </>
      )}

      <div className="mt-auto border-t border-slate-800 pt-3 text-[10px] leading-relaxed text-slate-500">
        Stage virtual {STAGE_W}×{STAGE_H}px · grid {gridScale.toFixed(2)} px/cm · visual{" "}
        {pxPerCmVisual.toFixed(2)} px/cm · grid minor {MINOR_GRID_CM}cm
        <br />
        Versi riwayat: {histVer}
      </div>
    </>
  );
}

export default function CanvasWorkspace({ project, assets, initialPlacements, isAdmin = false }: Props) {
  const [placements, setPlacements] = useState<PlacementLike[]>(
    sortByZ(initialPlacements.map(toLike)),
  );
  const [selectedId, setSelectedId] = useState<string | null>(null);
  /* ---------- multi-viewport: views + posisi spasial 3D ---------- */
  // Inisialisasi sinkron dari props (sintesis legacy bila perlu), lalu
  // disegarkan dari GET canvas-state saat mount (efek di bawah).
  const [views, setViews] = useState<ViewsState>(
    () => parseCanvasStateBlob(null, project.base_canvas_url ?? null).views,
  );
  const [spatial, setSpatialState] = useState<SpatialMap>({});
  const [activeView, setActiveView] = useState<ViewId>(() => {
    const initial = parseCanvasStateBlob(null, project.base_canvas_url ?? null).views;
    return getMasterView(initial) ?? "front";
  });
  const [renderingView, setRenderingView] = useState<ViewId | null>(null);
  const [viewError, setViewError] = useState<{ view: ViewId; message: string } | null>(null);
  const [showGrid, setShowGrid] = useState(true);
  const [snapToGrid, setSnapToGrid] = useState(false);
  const [nudgeStep, setNudgeStep] = useState<(typeof NUDGE_STEPS)[number]>(1);
  const [preset, setPreset] = useState(project.lighting_preset);
  const [lightIntensity, setLightIntensity] = useState(project.light_intensity ?? 1.0);
  const [lightWarmth, setLightWarmth] = useState(project.light_warmth ?? 0.5);
  const [lightAmbience, setLightAmbience] = useState(project.light_ambience ?? 0.5);
  const [lightingStatus, setLightingStatus] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const lightingTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const saveLighting = useCallback(
    (presetValue: string, intensity: number, warmth: number, ambience: number) => {
      setLightingStatus("saving");
      void updateProjectLighting(project.id, {
        lighting_preset: presetValue as LightingPreset,
        light_intensity: intensity,
        light_warmth: warmth,
        light_ambience: ambience,
      })
        .then(() => setLightingStatus("saved"))
        .catch(() => setLightingStatus("error"));
    },
    [project.id],
  );

  const scheduleLightingSave = useCallback(
    (presetValue: string, intensity: number, warmth: number, ambience: number) => {
      setLightingStatus("saving");
      if (lightingTimer.current) clearTimeout(lightingTimer.current);
      lightingTimer.current = setTimeout(() => {
        saveLighting(presetValue, intensity, warmth, ambience);
      }, 400);
    },
    [saveLighting],
  );

  const pickLighting = useCallback(
    (value: string) => {
      setPreset(value);
      presetRef.current = value;
      if (lightingTimer.current) clearTimeout(lightingTimer.current);
      saveLighting(value, lightIntensity, lightWarmth, lightAmbience);
    },
    [lightAmbience, lightIntensity, lightWarmth, saveLighting],
  );
  const [saveState, setSaveState] = useState<SaveState>("idle");
  const [error, setError] = useState<string | null>(null);
  const [maps, setMaps] = useState<ExportMaps | null>(null);
  const [exporting, setExporting] = useState(false);
  useLoadingWhile(exporting, "Mengekspor…");
  const [histVer, setHistVer] = useState(0);
  const [histSize, setHistSize] = useState({ past: 0, future: 0 });
  const [stageWidth, setStageWidth] = useState(880);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const [scaleLock, setScaleLock] = useState(true);
  const [photoH, setPhotoH] = useState<number | null>(null);
  const [trimCache, setTrimCache] = useState<
    Record<string, { trim: TrimBox | null; aspect: number | null }>
  >({});
  const trimInflight = useRef<Set<string>>(new Set());
  const [referenceImageUrl, setReferenceImageUrl] = useState<string | null>(
    project.reference_image_url ?? null,
  );
  // Base kanvas aktif hasil generate Meta AI (null = pakai referensi mentah).
  const [baseCanvasUrl, setBaseCanvasUrl] = useState<string | null>(
    project.base_canvas_url ?? null,
  );
  // Peringatan non-blokir dari apply-reference (toast kuning, kanvas tidak diubah).
  const [metaNotice, setMetaNotice] = useState<string | null>(null);
  const [selectedReference, setSelectedReference] = useState<ReferenceItem | null>(() =>
    project.reference_image_url
      ? {
          id: project.reference_id ?? "",
          source_url: "",
          image_url: project.reference_image_url,
          thumbnail_url: project.reference_image_url,
          category_slug: "",
          style_tags: [],
          color_palette: [],
          resolution: "",
          caption_text: "Referensi aktif",
          status: "approved",
        }
      : null,
  );
  const [referenceOpen, setReferenceOpen] = useState(false);
  const [referenceError, setReferenceError] = useState<string | null>(null);

  // Hidrasi metadata referensi aktif dari detail referensi (bukan memuat katalog penuh),
  // dengan fallback telusuri galeri lalu placeholder project.reference_image_url.
  useEffect(() => {
    const activeId = project.reference_id;
    if (!activeId) return;
    let cancelled = false;

    apiGetReference(activeId)
      .then((ref) => {
        if (cancelled) return;
        setSelectedReference(toReferenceItem(ref));
        setReferenceImageUrl(ref.image_url);
        setReferenceError(null);
      })
      .catch(() => {
        // Fallback 1: telusuri galeri (berguna bila single-get 404/gagal).
        return apiGet<{ items: ReferenceItem[] }>("/references?limit=100")
          .then((res) => {
            if (cancelled) return;
            const found = res.items.find((item) => item.id === activeId);
            if (found) {
              setSelectedReference(found);
              setReferenceImageUrl(found.image_url);
            }
          })
          .catch(() => {
            // Fallback 2: tetap placeholder dari project.reference_image_url.
          });
      });

    return () => {
      cancelled = true;
    };
  }, [project.reference_id]);

  const stageRef = useRef<StageHandle>(null);
  const past = useRef<HistoryEntry[]>([]);
  const future = useRef<HistoryEntry[]>([]);
  const dirty = useRef<Set<string>>(new Set());
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const viewportRef = useRef<HTMLDivElement>(null);
  const placementsRef = useRef(placements);
  const presetRef = useRef(preset);
  const spatialRef = useRef<SpatialMap>({});
  const viewsRef = useRef(views);
  // True bila views/spatial berubah tanpa placement kotor (mis. prompt view).
  const viewsDirty = useRef(false);

  useEffect(() => {
    placementsRef.current = placements;
  }, [placements]);

  useEffect(() => {
    viewsRef.current = views;
  }, [views]);

  /* Tulis spatial + tandai blob views kotor untuk flush berikutnya. */
  const setSpatial = useCallback(
    (next: SpatialMap | ((prev: SpatialMap) => SpatialMap)) => {
      setSpatialState((prev) => {
        const resolved = typeof next === "function" ? next(prev) : next;
        spatialRef.current = resolved;
        return resolved;
      });
      viewsDirty.current = true;
    },
    [],
  );

  /* Muat views + spatial tersimpan sekali saat mount (sintesis lokal aman). */
  useEffect(() => {
    let cancelled = false;
    getCanvasState(project.id)
      .then((state) => {
        if (cancelled) return;
        const parsed = parseCanvasStateBlob(
          state.canvas_json_state,
          project.base_canvas_url ?? null,
        );
        setViews(parsed.views);
        viewsRef.current = parsed.views;
        setSpatial((prev) =>
          mergeMissingSpatial(
            placementsRef.current,
            // Server mengisi yang hilang; edit lokal yang sudah ada menang.
            { ...parsed.spatial, ...prev },
            parsed.views,
            stageBoxFor(boothOf(project)),
          ),
        );
        const master = getMasterView(parsed.views);
        if (master) setActiveView(master);
      })
      .catch(() => {
        /* Jaringan gagal: sintesis lokal dari props tetap berlaku. */
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project.id]);

  /* ---- integrasi galeri: /references dapat membuka modal di canvas ini ---- */
  useEffect(() => {
    const onReferenceSelected = () => setReferenceOpen(true);
    window.addEventListener("reference-selected", onReferenceSelected);
    return () => window.removeEventListener("reference-selected", onReferenceSelected);
  }, []);

  const assetById = useMemo(() => {
    const map: Record<string, Asset> = {};
    assets.forEach((a) => {
      map[a.id] = a;
    });
    return map;
  }, [assets]);

  async function clearSelectedReference() {
    try {
      // ProjectUpdate.reference_id menerima null secara eksplisit; PATCH ini
      // mengosongkan referensi di DB tanpa mengubah field lain. Base generate
      // sengaja dipertahankan (non-destruktif): ia adalah kanvas kerja aktif.
      await apiSend("PATCH", `/projects/${project.id}`, { reference_id: null });
      setSelectedReference(null);
      setReferenceImageUrl(null);
      setReferenceError(null);
      setMetaNotice(null);
    } catch (err) {
      setReferenceError(err instanceof Error ? err.message : "Gagal menghapus referensi");
    }
  }

  const stageAssets = useMemo(() => {
    const map: Record<string, AssetInfo> = {};
    assets.forEach((a) => {
      map[a.id] = { id: a.id, name: a.name, imageUrl: a.nobg_png_url || a.original_url };
    });
    return map;
  }, [assets]);

  const booth = useMemo(
    () => ({
      booth_width_cm: project.booth_width_cm,
      booth_length_cm: project.booth_length_cm,
      booth_height_cm: project.booth_height_cm,
      booth_type: project.booth_type,
    }),
    [project],
  );

  const selected = placements.find((p) => p.id === selectedId) ?? null;
  const selectedAsset = selected ? assetById[selected.asset_id] : undefined;
  const displayScale = Math.min(1.35, stageWidth / STAGE_W);

  /* ---------- viewport aktif: proyeksi + background per view ---------- */
  const stageBox = useMemo(() => stageBoxFor(booth), [booth]);
  const masterView: ViewId = getMasterView(views) ?? "front";
  const renderedViews = useMemo(() => orderedRenderedViews(views), [views]);
  const activeEntry = views[activeView];
  // Belum ada render di mana pun (proyek baru / tanpa kunci): stage legacy
  // 1-grid agar placement tetap terlihat dan bisa diedit seperti dulu.
  const nothingRendered = renderedViews.length === 0;
  const isActiveRendered =
    activeEntry.status === "rendered" && !!activeEntry.base_image_url;
  const showStage = isActiveRendered || nothingRendered;
  // Frame master memakai 2D mentah tersimpan (byte-identik, tanpa drift);
  // view lain diproyeksikan dari (x, y, z).
  const viewPlacements = useMemo(() => {
    if (activeView === masterView || nothingRendered) return placements;
    return placements.map((p) => {
      const sp =
        spatial[p.id] ?? spatialFromMasterPlacement(p, masterView, stageBox);
      const ratio = depthLengthRatio(assetById[p.asset_id] ?? null);
      const geom = projectPlacement(p, sp, activeView, stageBox, ratio);
      return { ...p, ...geom };
    });
  }, [placements, spatial, activeView, masterView, nothingRendered, stageBox, assetById]);
  const viewSelected = useMemo(() => {
    if (!selectedId) return null;
    if (activeView === masterView || nothingRendered) return selected;
    return viewPlacements.find((p) => p.id === selectedId) ?? null;
  }, [selectedId, selected, viewPlacements, activeView, masterView, nothingRendered]);

  const ensureCalibrated = useCallback(
    async (asset: Asset): Promise<{ trim: TrimBox | null; aspect: number | null }> => {
      const cached = trimCache[asset.id];
      if (cached) return cached;
      if (trimInflight.current.has(asset.id)) return { trim: null, aspect: null };
      trimInflight.current.add(asset.id);
      try {
        const info = await measureImage(asset.nobg_png_url || asset.original_url);
        const entry = info
          ? { trim: info.trim, aspect: info.aspect }
          : { trim: null, aspect: null };
        setTrimCache((prev) =>
          prev[asset.id] ? prev : { ...prev, [asset.id]: entry },
        );
        return entry;
      } finally {
        trimInflight.current.delete(asset.id);
      }
    },
    [trimCache],
  );

  const pxPerCmVisual = useMemo(() => visualPxPerCm(photoH, booth), [photoH, booth]);

  // Hangatkan trim aset terpilih agar badge % Inspector sinkron.
  useEffect(() => {
    if (selectedAsset && !trimCache[selectedAsset.id]) {
      void ensureCalibrated(selectedAsset);
    }
  }, [selectedAsset, trimCache, ensureCalibrated]);

  const trueSizeForAsset = useCallback(
    (asset: Asset) => {
      const cal = trimCache[asset.id];
      return trueNodeSize(
        {
          dim_length_cm: asset.dim_length_cm,
          dim_width_cm: asset.dim_width_cm,
          dim_height_cm: asset.dim_height_cm,
        },
        pxPerCmVisual,
        cal?.trim ?? null,
        cal?.aspect ?? null,
      );
    },
    [trimCache, pxPerCmVisual],
  );

  const calibrationForPlacement = useCallback(
    (p: PlacementLike) => {
      const asset = assetById[p.asset_id];
      if (!asset) return null;
      const t = trueSizeForAsset(asset);
      return {
        lengthCm: asset.dim_length_cm,
        widthCm: asset.dim_width_cm,
        heightCm: asset.dim_height_cm,
        trueW: t.width,
        trueH: t.height,
      };
    },
    [assetById, trueSizeForAsset],
  );

  // Zona spasial aktif = zona unik dari aset yang benar-benar terpasang di kanvas.
  const placedAssetIds = useMemo(
    () => new Set(placements.map((p) => p.asset_id)),
    [placements],
  );
  const activeZones = useMemo(() => {
    const zoneSet = new Set<NonNullable<Asset["placement_zone"]>>();
    for (const asset of assets) {
      if (placedAssetIds.has(asset.id) && asset.placement_zone) {
        zoneSet.add(asset.placement_zone);
      }
    }
    return Array.from(zoneSet);
  }, [assets, placedAssetIds]);

  /* ---------- ukuran stage responsif (tanpa mengubah koordinat) ---------- */
  // PENTING: amati LEBAR KOLOM INDUK (viewportRef), BUKAN kotak stage yang
  // ukurannya diturunkan dari state ini — mengukur kotak itu sendiri
  // membentuk loop umpan-balik yang menyusut 2px/frame (border-box).
  useEffect(() => {
    const el = viewportRef.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width ?? 0;
      if (w > 0) setStageWidth(Math.min(STAGE_W * 1.35, Math.max(320, w)));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  /* ---------- tutup menu navigasi (klik luar / Escape) ---------- */
  useEffect(() => {
    if (!menuOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setMenuOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenuOpen(false);
    };
    window.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [menuOpen]);

  /* ---------- tutup drawer inspektor mobile via Escape ---------- */
  useEffect(() => {
    if (!inspectorOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setInspectorOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [inspectorOpen]);

  /* ---------- autosave (debounce 400 ms) ---------- */
  const flush = useCallback(async () => {
    const ids = [...dirty.current];
    if (ids.length === 0 && !viewsDirty.current) return;
    setSaveState("saving");
    try {
      const current = placementsRef.current;
      for (const id of ids) {
        const p = current.find((item) => item.id === id);
        if (!p) {
          dirty.current.delete(id);
          continue;
        }
        await apiSend<Placement>("PATCH", `/projects/${project.id}/placements/${id}`, {
          pos_x_px: p.pos_x_px,
          pos_y_px: p.pos_y_px,
          width_px: p.width_px,
          height_px: p.height_px,
          scale_ratio: p.scale_ratio,
          rotation_deg: p.rotation_deg,
          z_index: p.z_index,
          flip_x: p.flip_x,
          is_locked: p.is_locked,
        });
        dirty.current.delete(id);
      }
      await apiSend("PUT", `/projects/${project.id}/canvas-state`, {
        canvas_json_state: buildCanvasStateJson(
          current,
          viewsRef.current,
          spatialRef.current,
        ),
        lighting_preset: presetRef.current,
        light_intensity: lightIntensity,
        light_warmth: lightWarmth,
        light_ambience: lightAmbience,
      });
      viewsDirty.current = false;
      setSaveState("saved");
      setError(null);
    } catch (err) {
      setSaveState("error");
      setError(err instanceof Error ? err.message : "gagal menyimpan");
    }
  }, [project.id, lightAmbience, lightIntensity, lightWarmth]);

  const downloadPdf = useCallback(async () => {
    try {
      setExporting(true);
      setError(null);
      const { blob, fileName } = await exportProjectPdf(project.id);
      if (blob.size === 0) throw new Error("PDF kosong");
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = fileName;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "gagal mengunduh PDF");
    } finally {
      setExporting(false);
    }
  }, [project.id]);

  const scheduleSave = useCallback(() => {
    setSaveState("dirty");
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      void flush();
    }, 400);
  }, [flush]);

  useEffect(() => {
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, []);

  /* ---------- history (2D master + spatial 3D) ---------- */
  const snapshot = useCallback(() => {
    past.current.push({
      placements: placementsRef.current.map((p) => ({ ...p })),
      spatial: cloneSpatial(spatialRef.current),
    });
    if (past.current.length > 30) past.current.shift();
    future.current = [];
    setHistVer((v) => v + 1);
    setHistSize({ past: past.current.length, future: 0 });
  }, []);

  const undo = useCallback(() => {
    const prev = past.current.pop();
    if (!prev) return;
    future.current.push({
      placements: placementsRef.current.map((p) => ({ ...p })),
      spatial: cloneSpatial(spatialRef.current),
    });
    setPlacements(prev.placements);
    setSpatial(prev.spatial);
    prev.placements.forEach((p) => dirty.current.add(p.id));
    scheduleSave();
    setHistVer((v) => v + 1);
    setHistSize({ past: past.current.length, future: future.current.length });
  }, [scheduleSave, setSpatial]);

  const redo = useCallback(() => {
    const next = future.current.pop();
    if (!next) return;
    past.current.push({
      placements: placementsRef.current.map((p) => ({ ...p })),
      spatial: cloneSpatial(spatialRef.current),
    });
    setPlacements(next.placements);
    setSpatial(next.spatial);
    next.placements.forEach((p) => dirty.current.add(p.id));
    scheduleSave();
    setHistVer((v) => v + 1);
    setHistSize({ past: past.current.length, future: future.current.length });
  }, [scheduleSave, setSpatial]);

  /* ---------- mutasi ---------- */
  const update = useCallback(
    (id: string, patch: Partial<PlacementLike>, opts: { history?: boolean; save?: boolean } = {}) => {
      if (opts.history) snapshot();
      setPlacements((prev) => prev.map((p) => (p.id === id ? { ...p, ...patch } : p)));
      dirty.current.add(id);
      if (opts.save !== false) scheduleSave();
    },
    [scheduleSave, snapshot],
  );

  /* Update dalam FRAME VIEW AKTIF -> sinkron spatial + 2D master.
   *
   * Kontrak: posisi view -> (x, y, z) baru -> geometri master; ukuran view
   * diskalakan proporsional ke master; rotasi/flip/z/lock bebas-view.
   * Frame master & legacy-blank = jalur langsung (byte-identik).
   */
  const updateInView = useCallback(
    (id: string, patch: Partial<PlacementLike>, opts: { history?: boolean; save?: boolean } = {}) => {
      const touchesGeom =
        patch.pos_x_px !== undefined ||
        patch.pos_y_px !== undefined ||
        patch.width_px !== undefined ||
        patch.height_px !== undefined ||
        patch.scale_ratio !== undefined;
      if (!touchesGeom || activeView === masterView || nothingRendered) {
        update(id, patch, opts);
        return;
      }
      const master = placementsRef.current.find((p) => p.id === id);
      const currentView = viewPlacements.find((p) => p.id === id);
      if (!master || !currentView) {
        update(id, patch, opts);
        return;
      }
      if (opts.history) snapshot();
      // 1. Geometri view -> spatial baru.
      const mergedViewGeom = {
        pos_x_px: patch.pos_x_px ?? currentView.pos_x_px,
        pos_y_px: patch.pos_y_px ?? currentView.pos_y_px,
        width_px: patch.width_px ?? currentView.width_px,
        height_px: patch.height_px ?? currentView.height_px,
      };
      const currentSpatial =
        spatialRef.current[id] ?? spatialFromMasterPlacement(master, masterView, stageBox);
      const nextSpatial = spatialFromViewGeom(mergedViewGeom, activeView, stageBox, currentSpatial);
      setSpatial((prev) => ({ ...prev, [id]: nextSpatial }));
      // 2. Spatial -> posisi 2D master.
      const ratio = depthLengthRatio(assetById[master.asset_id] ?? null);
      const masterGeom = projectPlacement(master, nextSpatial, masterView, stageBox, ratio);
      const masterPatch: Partial<PlacementLike> = {
        pos_x_px: round1(masterGeom.pos_x_px),
        pos_y_px: round1(masterGeom.pos_y_px),
      };
      // 3. Ukuran view -> skala proporsional master.
      if (patch.width_px !== undefined || patch.height_px !== undefined) {
        if (activeView === "top") {
          // Tinggi footprint = kedalaman (bukan tinggi master): abaikan nilai
          // tinggi, terapkan skala seragam dari rasio lebar.
          const k = (patch.width_px ?? currentView.width_px) / Math.max(1, currentView.width_px);
          masterPatch.width_px = Math.max(8, round1(master.width_px * k));
          masterPatch.height_px = Math.max(8, round1(master.height_px * k));
          masterPatch.scale_ratio = master.scale_ratio * k;
        } else {
          const kw = (patch.width_px ?? currentView.width_px) / Math.max(1, currentView.width_px);
          const kh = (patch.height_px ?? currentView.height_px) / Math.max(1, currentView.height_px);
          masterPatch.width_px = Math.max(8, round1(master.width_px * kw));
          masterPatch.height_px = Math.max(8, round1(master.height_px * kh));
        }
        if (patch.scale_ratio !== undefined) masterPatch.scale_ratio = patch.scale_ratio;
      }
      // 4. Kunci bebas-view diteruskan apa adanya.
      if (patch.rotation_deg !== undefined) masterPatch.rotation_deg = patch.rotation_deg;
      if (patch.flip_x !== undefined) masterPatch.flip_x = patch.flip_x;
      if (patch.z_index !== undefined) masterPatch.z_index = patch.z_index;
      if (patch.is_locked !== undefined) masterPatch.is_locked = patch.is_locked;
      setPlacements((prev) => prev.map((p) => (p.id === id ? { ...p, ...masterPatch } : p)));
      dirty.current.add(id);
      if (opts.save !== false) scheduleSave();
    },
    [activeView, masterView, nothingRendered, viewPlacements, stageBox, assetById, snapshot, scheduleSave, update, setSpatial],
  );

  /* Kalibrasi % dalam frame view aktif (lebar side dinormalisasi rasio). */
  const calibrationForView = useCallback(
    (p: PlacementLike) => {
      const cal = calibrationForPlacement(p);
      if (!cal || activeView === masterView || nothingRendered) return cal;
      if (activeView === "side") {
        const ratio = depthLengthRatio(assetById[p.asset_id] ?? null);
        return { ...cal, trueW: cal.trueW * ratio };
      }
      return cal;
    },
    [calibrationForPlacement, activeView, masterView, nothingRendered, assetById],
  );

  const addAsset = useCallback(
    async (asset: Asset, dropX?: number, dropY?: number) => {
      const box = boothRect(booth);
      const cal = await ensureCalibrated(asset);
      const dims = {
        dim_length_cm: asset.dim_length_cm,
        dim_width_cm: asset.dim_width_cm,
        dim_height_cm: asset.dim_height_cm,
      };
      const base = trueNodeSize(dims, pxPerCmVisual, cal.trim, cal.aspect);
      // Titik jangkar: tengah (klik) atau titik drop; faktor perspektif
      // dihitung SEKALI dari tepi bawah (kontak lantai) — bukan saat drag.
      const cx = dropX ?? box.x + box.width / 2;
      const cy = dropY ?? box.y + box.height / 2;
      // Titik drop dalam frame view aktif -> spatial -> frame master.
      // Klik "+ Kanvas" (tanpa drop) selalu memakai tengah master.
      let mx = cx;
      let my = cy;
      if (
        dropX !== undefined &&
        dropY !== undefined &&
        activeView !== masterView &&
        !nothingRendered
      ) {
        const seed: SpatialPos = { x: 0.5, y: 0, z: 0.5 };
        const pt =
          activeView === "top"
            ? { cx: dropX, bottom: dropY }
            : { cx: dropX, bottom: dropY + base.height / 2 };
        const sp = unprojectToSpatial(pt, activeView, stageBox, seed);
        const mpt = projectSpatial(sp, masterView, stageBox);
        mx = mpt.cx;
        my = mpt.bottom - base.height / 2;
      }
      const factor = perspectiveFactorAtY(my + base.height / 2, box);
      const width = base.width * factor;
      const height = base.height * factor;
      const x = mx - width / 2;
      const y = my - height / 2;
      try {
        const created = await apiSend<Placement>("POST", `/projects/${project.id}/placements`, {
          asset_id: asset.id,
          pos_x_px: Math.round(x * 10) / 10,
          pos_y_px: Math.round(y * 10) / 10,
          width_px: Math.round(width * 10) / 10,
          height_px: Math.round(height * 10) / 10,
          scale_ratio: Math.round(factor * 1000) / 1000,
          z_index: nextTopZ(placementsRef.current),
        });
        if (!created) return;
        snapshot();
        const like = toLike(created);
        setPlacements((prev) => sortByZ([...prev, like]));
        setSpatial((prev) => ({
          ...prev,
          [like.id]: spatialFromMasterPlacement(like, masterView, stageBox),
        }));
        setSelectedId(created.id);
        setSaveState("saved");
        setError(null);
      } catch (err) {
        setError(err instanceof Error ? err.message : "gagal menambah aset");
      }
    },
    [booth, project.id, snapshot, ensureCalibrated, pxPerCmVisual, activeView, masterView, nothingRendered, stageBox, setSpatial],
  );

  const resetScale = useCallback(async () => {
    if (!selected || !selectedAsset || selected.is_locked) return;
    const cal = await ensureCalibrated(selectedAsset);
    const t = trueNodeSize(
      {
        dim_length_cm: selectedAsset.dim_length_cm,
        dim_width_cm: selectedAsset.dim_width_cm,
        dim_height_cm: selectedAsset.dim_height_cm,
      },
      pxPerCmVisual,
      cal.trim,
      cal.aspect,
    );
    update(
      selected.id,
      { width_px: t.width, height_px: t.height, scale_ratio: 1 },
      { history: true },
    );
  }, [selected, selectedAsset, ensureCalibrated, pxPerCmVisual, update]);

  const removePlacement = useCallback(
    async (id: string, withHistory = true) => {
      const target = placementsRef.current.find((p) => p.id === id);
      if (!target) return;
      if (target.is_locked) {
        setError("Aset terkunci — buka Lock Position dulu untuk menghapus.");
        return;
      }
      if (withHistory) snapshot();
      setPlacements((prev) => prev.filter((p) => p.id !== id));
      setSpatial((prev) => {
        if (!(id in prev)) return prev;
        const next = { ...prev };
        delete next[id];
        return next;
      });
      dirty.current.delete(id);
      setSelectedId(null);
      scheduleSave();
      try {
        await apiSend("DELETE", `/projects/${project.id}/placements/${id}`);
        setSaveState("saved");
      } catch (err) {
        setError(err instanceof Error ? err.message : "gagal menghapus");
      }
    },
    [project.id, snapshot, setSpatial, scheduleSave],
  );

  const duplicate = useCallback(
    async (id: string) => {
      const src = placementsRef.current.find((p) => p.id === id);
      if (!src) return;
      try {
        const created = await apiSend<Placement>("POST", `/projects/${project.id}/placements`, {
          asset_id: src.asset_id,
          pos_x_px: src.pos_x_px + 24,
          pos_y_px: src.pos_y_px + 24,
          width_px: src.width_px,
          height_px: src.height_px,
          scale_ratio: src.scale_ratio,
          rotation_deg: src.rotation_deg,
          z_index: nextTopZ(placementsRef.current),
          flip_x: src.flip_x,
          is_locked: false,
        });
        if (!created) return;
        snapshot();
        const like = toLike(created);
        setPlacements((prev) => sortByZ([...prev, like]));
        setSpatial((prev) => ({
          ...prev,
          [like.id]: spatialFromMasterPlacement(like, masterView, stageBox),
        }));
        setSelectedId(created.id);
      } catch (err) {
        setError(err instanceof Error ? err.message : "gagal menduplikat");
      }
    },
    [project.id, snapshot, masterView, stageBox, setSpatial],
  );

  const nudge = useCallback(
    (dx: number, dy: number, step: number) => {
      if (!viewSelected || viewSelected.is_locked) return;
      snapshot();
      updateInView(
        viewSelected.id,
        {
          pos_x_px: viewSelected.pos_x_px + dx * step,
          pos_y_px: viewSelected.pos_y_px + dy * step,
        },
        { save: true },
      );
    },
    [viewSelected, snapshot, updateInView],
  );

  const changeLayer = useCallback(
    (dir: LayerAction) => {
      if (!selected || selected.is_locked) return;
      const prev = placementsRef.current;
      const next = reorderLayer(prev, selected.id, dir);
      const prevZById = new Map(prev.map((p) => [p.id, p.z_index]));
      const changed = next.some((p) => prevZById.get(p.id) !== p.z_index);
      if (!changed && next.every((p, i) => prev[i]?.id === p.id)) return;

      snapshot();
      setPlacements(next);
      next.forEach((p) => {
        if (prevZById.get(p.id) !== p.z_index) {
          dirty.current.add(p.id);
        }
      });
      scheduleSave();
    },
    [scheduleSave, selected, snapshot],
  );

  const toggleFlip = useCallback(() => {
    if (!selected || selected.is_locked) return;
    update(selected.id, { flip_x: !selected.flip_x }, { history: true });
  }, [selected, update]);

  /* ---------- keyboard ---------- */
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const el = e.target as HTMLElement | null;
      const tag = el?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || el?.isContentEditable) return;

      const ctrl = e.ctrlKey || e.metaKey;
      if (ctrl && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) redo();
        else undo();
        return;
      }
      if (ctrl && e.key.toLowerCase() === "y") {
        e.preventDefault();
        redo();
        return;
      }
      if (e.key === "Escape") {
        setSelectedId(null);
        return;
      }
      if (!selected) return;
      if (e.key === "Delete" || e.key === "Backspace") {
        e.preventDefault();
        void removePlacement(selected.id);
        return;
      }
      const step = e.shiftKey ? 10 : e.altKey ? 2 : 1;
      const delta: Record<string, [number, number]> = {
        ArrowLeft: [-1, 0],
        ArrowRight: [1, 0],
        ArrowUp: [0, -1],
        ArrowDown: [0, 1],
      };
      const d = delta[e.key];
      if (!d) return;
      e.preventDefault();
      nudge(d[0], d[1], step);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [nudge, redo, removePlacement, selected, undo]);

  /* ---------- ekspor 3 peta ---------- */
  const runExport = useCallback(async (): Promise<ExportMaps> => {
    setExporting(true);
    try {
      const result = await stageRef.current?.exportMaps();
      if (!result) throw new Error("kanvas belum siap untuk diekspor");
      setMaps(result);
      return result;
    } catch (err) {
      setError(err instanceof Error ? err.message : "ekspor gagal");
      throw err;
    } finally {
      setExporting(false);
    }
  }, []);

  const handleDrop = useCallback(
    (e: React.DragEvent<HTMLDivElement>) => {
      e.preventDefault();
      const assetId = e.dataTransfer.getData("text/asset-id");
      const asset = assetById[assetId];
      if (!asset || !boxRef.current) return;
      const rect = boxRef.current.getBoundingClientRect();
      const sx = (e.clientX - rect.left) / displayScale;
      const sy = (e.clientY - rect.top) / displayScale;
      // Ukuran kalibrasi dihitung di addAsset; di sini teruskan titik tengah.
      let x = sx;
      let y = sy;
      if (snapToGrid) {
        const box = boothRect(booth);
        const stepPx = MINOR_GRID_CM * pxPerCm(booth);
        x = box.x + Math.round((x - box.x) / stepPx) * stepPx;
        y = box.y + Math.round((y - box.y) / stepPx) * stepPx;
      }
      x = clamp(x, 0, STAGE_W);
      y = clamp(y, 0, STAGE_H);
      void addAsset(asset, x, y);
    },
    [addAsset, assetById, booth, displayScale, snapToGrid],
  );

  const scale = pxPerCm(booth);

  // Kanvas 2D aktif per viewport: URL view ter-render; bila belum ada
  // render, fallback legacy (base generate lalu referensi mentah).
  const activeCanvasUrl = isActiveRendered
    ? activeEntry.base_image_url
    : resolveBaseCanvasUrl({
        base_canvas_url: baseCanvasUrl,
        reference_image_url: referenceImageUrl,
      });
  const isGeneratedBase = isActiveRendered || baseCanvasUrl != null;

  /* Segarkan views dari server (sesudah apply-reference mengganti master). */
  const refreshViewsFromServer = useCallback(
    async (baseUrl: string | null) => {
      try {
        const state = await getCanvasState(project.id);
        const parsed = parseCanvasStateBlob(state.canvas_json_state, baseUrl);
        setViews(parsed.views);
        viewsRef.current = parsed.views;
        setSpatial((prev) =>
          mergeMissingSpatial(
            placementsRef.current,
            // Server mengisi yang hilang; edit lokal yang sudah ada menang.
            { ...parsed.spatial, ...prev },
            parsed.views,
            stageBoxFor(boothOf(project)),
          ),
        );
        const master = getMasterView(parsed.views);
        if (master) setActiveView(master);
      } catch {
        /* Pertahankan state lokal bila jaringan gagal. */
      }
    },
    [project, setSpatial],
  );

  /* Prompt kustom per view (langsung ke state views + autosave blob). */
  const changeViewPrompt = useCallback(
    (view: ViewId, value: string) => {
      setViews((prev) => ({ ...prev, [view]: { ...prev[view], prompt: value } }));
      viewsDirty.current = true;
      scheduleSave();
    },
    [scheduleSave],
  );

  /* Render/re-render satu viewport (sequential: satu job dalam satu waktu). */
  const runViewRender = useCallback(
    async (view: ViewId) => {
      if (renderingView) return;
      setRenderingView(view);
      setViewError(null);
      try {
        const prompt = viewsRef.current[view].prompt || undefined;
        const result = await renderProjectView(project.id, view, prompt);
        if (result.ok && result.views) {
          const coerced = coerceViewsState(result.views);
          setViews(coerced);
          viewsRef.current = coerced;
          // Re-render master ikut menyegarkan base global (server write).
          setBaseCanvasUrl(result.base_canvas_url);
          // Heal deterministik: bila flush yang sedang in-flight sempat
          // menimpa views server dengan state pra-render, PUT susulan ini
          // (membaca viewsRef segar saat dieksekusi) memulihkannya <1 dtk.
          viewsDirty.current = true;
          scheduleSave();
        } else {
          setViewError({ view, message: result.error || "Render gagal." });
        }
      } catch (err) {
        setViewError({
          view,
          message: err instanceof Error ? err.message : "Render gagal.",
        });
      } finally {
        setRenderingView(null);
      }
    },
    [project.id, renderingView, scheduleSave],
  );

  /* ---------- kalibrasi skala fisik (visual, tak mengubah koordinat) ---------- */
  // Muat dimensi natural foto latar -> tinggi rect contain-fit untuk jangkar cm.
  useEffect(() => {
    let cancelled = false;
    setPhotoH(null);
    if (!activeCanvasUrl) return;
    measureImage(activeCanvasUrl).then((info) => {
      if (cancelled || !info) return;
      const rect = containRect(info.naturalW, info.naturalH, boothRect(booth));
      setPhotoH(rect.height);
    });
    return () => {
      cancelled = true;
    };
  }, [activeCanvasUrl, booth]);

  const activeReference = selectedReference;
  const activeStyleSlug =
    activeReference?.category_slug || activeReference?.category_slugs?.[0] || "";
  const activeStyleLabel = activeStyleSlug ? STYLE_LABELS[activeStyleSlug] ?? activeStyleSlug : "";
  const syncableLighting = activeReference?.lighting_profile
    ? SYNCABLE_LIGHTING[activeReference.lighting_profile]
    : undefined;

  return (
    <section
      className={`mt-4 grid gap-5 px-4 text-slate-200 sm:mt-6 sm:px-6 ${
        inspectorOpen ? "lg:grid-cols-[minmax(0,1fr)_320px]" : ""
      }`}
    >
      {/* ---- kolom kiri: toolbar + kanvas + daftar aset ---- */}
      <div className="flex min-w-0 flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-slate-800 bg-panel backdrop-blur-xl px-3 py-2">
          <div ref={menuRef} className="relative">
            <MetallicButton
              type="button"
              size="sm"
              onClick={() => setMenuOpen((prev) => !prev)}
              aria-expanded={menuOpen}
              aria-label="Menu navigasi"
              title="Menu navigasi"
            >
              ☰ Menu
            </MetallicButton>
            {menuOpen && (
              <div className="absolute left-0 top-full z-40 mt-2 flex w-44 flex-col gap-1 rounded-2xl border border-slate-700 bg-[#0B0E18] p-2 shadow-2xl">
                <Link
                  href="/"
                  onClick={() => setMenuOpen(false)}
                  className="rounded-xl px-3 py-2 text-[11px] font-medium text-slate-200 transition hover:bg-white/5"
                >
                  Semua Project
                </Link>
                {isAdmin && (
                  <Link
                    href="/admin"
                    onClick={() => setMenuOpen(false)}
                    className="rounded-xl px-3 py-2 text-[11px] font-medium text-slate-200 transition hover:bg-white/5"
                  >
                    Dasbor Admin
                  </Link>
                )}
              </div>
            )}
          </div>
          <MetallicButton
            type="button"
            size="sm"
            onClick={undo}
            disabled={histSize.past === 0}
            title="Ctrl+Z"
          >
            ↶ Undo
          </MetallicButton>
          <MetallicButton
            type="button"
            size="sm"
            onClick={redo}
            disabled={histSize.future === 0}
            title="Ctrl+Shift+Z / Ctrl+Y"
          >
            Redo ↷
          </MetallicButton>
          <MetallicButton
            type="button"
            size="sm"
            onClick={() => setInspectorOpen((prev) => !prev)}
            aria-pressed={inspectorOpen}
            paused={!inspectorOpen}
            title="Tampilkan/sembunyikan Inspektor"
            className={inspectorOpen ? undefined : "opacity-60"}
          >
            <span
              aria-hidden="true"
              className={`h-1.5 w-1.5 rounded-full ${
                inspectorOpen ? "bg-cyan-300" : selected ? "bg-amber-300" : "bg-slate-600"
              }`}
            />
            Inspektor
          </MetallicButton>
          <MetallicButton
            type="button"
            size="sm"
            onClick={() => setScaleLock((prev) => !prev)}
            aria-pressed={scaleLock}
            paused={!scaleLock}
            title="Kunci resize ke 85%–115% ukuran fisik sejati"
            className={scaleLock ? undefined : "opacity-60"}
          >
            <span aria-hidden="true">{scaleLock ? "🔒" : "🔓"}</span>
            {`Kunci Skala: ${scaleLock ? "Aktif" : "Bebas"}`}
          </MetallicButton>
          <span
            className="notranslate font-mono text-[10px] text-slate-500"
            translate="no"
            title="Dimensi booth fisik (lebar × panjang × tinggi)"
          >
            {(booth.booth_width_cm / 100).toFixed(2)} m ×{" "}
            {(booth.booth_length_cm / 100).toFixed(2)} m ×{" "}
            {(booth.booth_height_cm / 100).toFixed(2)} m
          </span>
          <span className="mx-1 h-4 w-px bg-slate-800" />
          <label className="flex items-center gap-1.5 text-[11px] text-slate-300 cursor-pointer">
            <input type="checkbox" checked={showGrid} onChange={(e) => setShowGrid(e.target.checked)} className="accent-sky-400" />
            Grid
          </label>
          <label className="flex items-center gap-1.5 text-[11px] text-slate-300 cursor-pointer">
            <input type="checkbox" checked={snapToGrid} onChange={(e) => setSnapToGrid(e.target.checked)} className="accent-sky-400" />
            Snap
          </label>
          <span className="text-[10px] text-slate-500">Preset: {preset}</span>
          <span className="ml-auto flex items-center gap-2 text-[11px]">
            <span className={saveState === "error" ? "text-red-300" : "text-slate-400"}>
              {saveState === "saving"
                ? "Menyimpan…"
                : saveState === "dirty"
                  ? "Belum tersimpan"
                  : saveState === "error"
                    ? "Gagal menyimpan"
                    : saveState === "saved"
                      ? "Tersimpan"
                      : "Idle"}
            </span>
            <MetallicButton type="button" size="sm" onClick={() => void flush()}>
              Simpan
            </MetallicButton>
            <MetallicButton
              type="button"
              size="sm"
              onClick={() => void downloadPdf()}
              disabled={exporting}
            >
              {exporting ? "Mengunduh PDF…" : "Export PDF Layout"}
            </MetallicButton>
            <MetallicButton
              type="button"
              size="sm"
              onClick={() => void runExport()}
              disabled={exporting}
            >
              {exporting ? "Mengekspor…" : "Preview 3 Peta"}
            </MetallicButton>
          </span>
        </div>

        {!nothingRendered && (
          <ViewportTabs
            views={views}
            activeView={activeView}
            onSelect={setActiveView}
            busy={renderingView !== null}
          />
        )}

        <div ref={viewportRef} className="w-full">
        {showStage ? (
        <div
          ref={boxRef}
          onDragOver={(e) => e.preventDefault()}
          onDrop={handleDrop}
          className="mx-auto overflow-hidden rounded-3xl border border-slate-800 bg-slate-950 neon-border"
          style={{ width: Math.round(STAGE_W * displayScale) }}
        >
          <KonvaStage
            ref={stageRef}
            booth={booth}
            placements={viewPlacements}
            assets={stageAssets}
            selectedId={selectedId}
            displayScale={displayScale}
            showGrid={showGrid}
            snapToGrid={snapToGrid}
            lightingPreset={preset}
            light_intensity={lightIntensity}
            light_warmth={lightWarmth}
            light_ambience={lightAmbience}
            onSelect={setSelectedId}
            onChange={(id, patch) => updateInView(id, patch, { save: false })}
            onCommit={scheduleSave}
            onGestureStart={snapshot}
            referenceImageUrl={activeCanvasUrl}
            isGeneratedBase={isGeneratedBase}
            scaleLock={scaleLock}
            activeView={activeView}
            calibrationForPlacement={calibrationForView}
          />
        </div>
        ) : (
        <ReadyToRenderPanel
          view={activeView}
          views={views}
          prompt={views[activeView].prompt}
          onPromptChange={(value) => changeViewPrompt(activeView, value)}
          onRender={() => void runViewRender(activeView)}
          rendering={renderingView !== null}
          error={viewError?.view === activeView ? viewError.message : null}
        />
        )}
        </div>

        {showStage && !nothingRendered && (
          <ViewRenderControls
            view={activeView}
            prompt={views[activeView].prompt}
            onPromptChange={(value) => changeViewPrompt(activeView, value)}
            onRender={() => void runViewRender(activeView)}
            rendering={renderingView !== null}
            error={viewError?.view === activeView ? viewError.message : null}
            isMaster={views[activeView].is_master}
          />
        )}

        {inspectorOpen && (
          <aside className="flex flex-col gap-2 rounded-3xl border border-slate-800 bg-panel p-4 backdrop-blur-xl neon-border lg:hidden">
            <InspectorPanel
              placementsCount={placements.length}
              selected={viewSelected}
              selectedAsset={selectedAsset}
              trim={selectedAsset ? (trimCache[selectedAsset.id]?.trim ?? null) : null}
              trimAspect={selectedAsset ? (trimCache[selectedAsset.id]?.aspect ?? null) : null}
              pxPerCmVisual={pxPerCmVisual}
              gridScale={scale}
              histVer={histVer}
              nudgeStep={nudgeStep}
              onClose={() => setInspectorOpen(false)}
              onUpdate={updateInView}
              onNudge={nudge}
              onSetNudgeStep={setNudgeStep}
              onChangeLayer={changeLayer}
              onToggleFlip={toggleFlip}
              onDuplicate={(id) => void duplicate(id)}
              onRemove={(id) => void removePlacement(id)}
              onResetScale={() => void resetScale()}
            />
          </aside>
        )}

        {error && <div className="mx-auto mt-2 w-full rounded-lg bg-red-500/10 px-3 py-2 text-[11px] text-red-300">{error}</div>}

        <div className="mt-3 w-full">
          <LightingPanel
            values={{
              lighting_preset: preset,
              light_intensity: lightIntensity,
              light_warmth: lightWarmth,
              light_ambience: lightAmbience,
            }}
            onChange={(next) => {
              setLightIntensity(next.light_intensity);
              setLightWarmth(next.light_warmth);
              setLightAmbience(next.light_ambience);
              scheduleLightingSave(next.lighting_preset, next.light_intensity, next.light_warmth, next.light_ambience);
            }}
            onPresetChange={pickLighting}
            status={lightingStatus}
          />
        </div>

        {/* ---- Selected reference preview (BackgroundLayer) ---- */}
        <div className="rounded-2xl border border-white/10 bg-[#05050A]/80 p-3 backdrop-blur-xl">
          <div className="flex flex-col gap-3">
            {activeReference ? (
              <>
                {activeReference.caption_text && (
                  <p className="truncate text-xs font-semibold text-slate-100">
                    {activeReference.caption_text}
                  </p>
                )}
                <div
                  className={
                    isGeneratedBase && baseCanvasUrl
                      ? "grid grid-cols-2 gap-3"
                      : "flex justify-start"
                  }
                >
                  <figure className="flex min-w-0 flex-col items-center gap-1">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={activeReference.thumbnail_url || activeReference.image_url}
                      alt={activeReference.caption_text || "Referensi aktif"}
                      title="Referensi asli — pembanding desain & warna"
                      loading="lazy"
                      decoding="async"
                      className="aspect-video w-full rounded-xl border border-white/10 bg-slate-950 object-cover"
                    />
                    <figcaption className="text-[9px] font-semibold uppercase tracking-wider text-slate-500">
                      Referensi
                    </figcaption>
                  </figure>
                  {isGeneratedBase && baseCanvasUrl && (
                    <figure className="flex min-w-0 flex-col items-center gap-1">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={baseCanvasUrl}
                        alt="Base kanvas hasil generate"
                        title="Base kanvas hasil generate"
                        loading="lazy"
                        decoding="async"
                        className="aspect-video w-full rounded-xl border border-emerald-300/40 bg-slate-950 object-cover"
                      />
                      <figcaption className="text-[9px] font-semibold uppercase tracking-wider text-emerald-300/80">
                        Base
                      </figcaption>
                    </figure>
                  )}
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="whitespace-nowrap rounded-full bg-gradient-to-r from-cyan-400/15 to-fuchsia-400/15 px-2 py-0.5 text-[10px] font-semibold text-cyan-100 ring-1 ring-inset ring-cyan-300/25">
                      {activeStyleLabel || "Referensi"}
                    </span>
                    {isGeneratedBase && (
                      <span className="whitespace-nowrap rounded-full border border-emerald-300/30 bg-emerald-400/10 px-2 py-0.5 text-[10px] font-semibold text-emerald-100">
                        Base Generate
                      </span>
                    )}
                  </div>
                  <div className="ml-auto flex items-center gap-1.5">
                    <MetallicButton
                      type="button"
                      size="sm"
                      onClick={() => setReferenceOpen(true)}
                    >
                      Ganti
                    </MetallicButton>
                    <MetallicButton
                      type="button"
                      size="sm"
                      onClick={() => void clearSelectedReference()}
                      className="text-red-200"
                    >
                      Hapus
                    </MetallicButton>
                    {syncableLighting && (
                      <MetallicButton
                        type="button"
                        size="sm"
                        onClick={() => pickLighting(syncableLighting)}
                        title="Terapkan lighting_profile referensi ke preset Lighting & Mood"
                      >
                        Sinkron Cahaya
                      </MetallicButton>
                    )}
                  </div>
                </div>
              </>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-slate-500">Belum ada — pilih referensi di galeri. Penerapan berjalan 2 tahap otomatis.</span>
                <MetallicButton
                  type="button"
                  size="sm"
                  onClick={() => setReferenceOpen(true)}
                  className="ml-auto"
                >
                  Pilih Referensi
                </MetallicButton>
              </div>
            )}
          </div>
          {referenceError && (
            <p className="mt-2 text-[10px] text-red-300">{referenceError}</p>
          )}
          {metaNotice && (
            <div className="mt-2 flex items-start justify-between gap-2 rounded-xl border border-amber-300/25 bg-amber-400/10 px-3 py-2">
              <p className="text-[10px] leading-relaxed text-amber-100">{metaNotice}</p>
              <MetallicButton
                type="button"
                size="icon"
                onClick={() => setMetaNotice(null)}
                aria-label="Tutup peringatan"
                className="shrink-0"
              >
                ✕
              </MetallicButton>
            </div>
          )}
        </div>

        {error && (
          <div className="rounded-2xl border border-red-900/60 bg-red-950/40 px-4 py-2.5 text-xs text-red-200">
            {error}
          </div>
        )}

        <div className="rounded-3xl border border-slate-800 bg-panel backdrop-blur-xl p-5 neon-border">
          <h3 className="text-[11px] uppercase tracking-widest text-slate-400">
            Aset siap ditempatkan · {assets.length}
          </h3>
          <p className="mt-1 text-[11px] text-slate-500">
            Klik “+ Kanvas” atau tarik kartu ke area kanvas.
          </p>
          <ul className="mt-3 grid gap-2 sm:grid-cols-2">
            {assets.map((asset) => (
              <li
                key={asset.id}
                draggable
                onDragStart={(e) => e.dataTransfer.setData("text/asset-id", asset.id)}
                className="flex items-center gap-3 rounded-2xl border border-slate-800 bg-slate-950/60 p-3 hover:border-sky-500/50 transition cursor-grab"
              >
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={asset.nobg_png_url || asset.original_url}
                  alt={asset.name}
                  className="h-10 w-10 shrink-0 rounded-lg border border-slate-800 bg-slate-900 object-contain"
                />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs text-slate-200">{asset.name}</p>
                  <p className="font-mono text-[10px] text-slate-500">
                    {asset.dim_length_cm}×{asset.dim_width_cm}×{asset.dim_height_cm} cm
                  </p>
                </div>
                <MetallicButton
                  type="button"
                  size="sm"
                  onClick={() => void addAsset(asset)}
                >
                  + Kanvas
                </MetallicButton>
              </li>
            ))}

            {assets.length === 0 && (
              <li className="text-xs text-slate-500">
                Belum ada aset. Unggah foto barang di panel di bawah, lalu tempatkan ke kanvas.
              </li>
            )}
          </ul>
        </div>

        <AIRenderStudioPanel
          projectId={project.id}
          lightingPreset={preset}
          lightingIntensity={lightIntensity}
          lightingWarmth={lightWarmth}
          lightingAmbience={lightAmbience}
          referenceId={project.reference_id}
          referenceTitle={activeReference?.caption_text?.trim() || "Referensi aktif"}
          placementCount={placements.length}
          zones={activeZones}
          onLightingPresetChange={pickLighting}
          onExportMaps={runExport}
        />
      </div>

      {/* ---- kolom kanan: inspector ---- */}
      {inspectorOpen && (
        <aside className="hidden flex-col gap-3 rounded-3xl border border-slate-800 bg-panel backdrop-blur-xl p-5 neon-border lg:flex">
          <InspectorPanel
            placementsCount={placements.length}
            selected={viewSelected}
            selectedAsset={selectedAsset}
            trim={selectedAsset ? (trimCache[selectedAsset.id]?.trim ?? null) : null}
            trimAspect={selectedAsset ? (trimCache[selectedAsset.id]?.aspect ?? null) : null}
            pxPerCmVisual={pxPerCmVisual}
            gridScale={scale}
            histVer={histVer}
            nudgeStep={nudgeStep}
            onClose={() => setInspectorOpen(false)}
            onUpdate={updateInView}
            onNudge={nudge}
            onSetNudgeStep={setNudgeStep}
            onChangeLayer={changeLayer}
            onToggleFlip={toggleFlip}
            onDuplicate={(id) => void duplicate(id)}
            onRemove={(id) => void removePlacement(id)}
            onResetScale={() => void resetScale()}
          />
        </aside>
      )}

      {/* ---- modal preview 3 peta ---- */}
      {maps && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/85 p-4">
          <div className="max-h-[90vh] w-full max-w-5xl overflow-y-auto rounded-2xl border border-slate-800 bg-slate-900 p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-100">Preview 3 Peta Ekspor</h2>
              <MetallicButton type="button" size="sm" onClick={() => setMaps(null)}>
                Tutup
              </MetallicButton>
            </div>
            <div className="mt-4 grid gap-4 md:grid-cols-3">
              {(
                [
                  ["composite.png", maps.composite],
                  ["protection_mask.png", maps.mask],
                  ["layout_guide.png", maps.layout],
                ] as const
              ).map(([label, url]) => (
                <figure key={label} className="flex flex-col gap-2">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={url}
                    alt={label}
                    className="w-full rounded-lg border border-slate-800 bg-slate-950"
                  />
                  <figcaption className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[10px] text-slate-400">{label}</span>
                    <MetallicButton
                      type="button"
                      size="sm"
                      onClick={() => downloadDataUrl(url, label)}
                    >
                      Unduh
                    </MetallicButton>
                  </figcaption>
                  <MetallicButton
                    type="button"
                    size="sm"
                    onClick={() => {
                      void navigator.clipboard?.write([
                        new ClipboardItem({ "image/png": dataUrlToBlob(url) }),
                      ]);
                    }}
                  >
                    salin ke clipboard
                  </MetallicButton>
                </figure>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* ---- Pilih referensi galeri (apply-reference) ---- */}
      <ReferenceSelectorModal
        projectId={project.id}
        isOpen={referenceOpen}
        isAdmin={isAdmin}
        onClose={() => setReferenceOpen(false)}
        onDeleted={(referenceId) => {
          if (selectedReference?.id === referenceId) void clearSelectedReference();
        }}
        onApplied={(reference, detail) => {
          setSelectedReference(reference);
          setReferenceImageUrl(detail.reference_image_url ?? reference.image_url);
          // Base generate dari server (null = fallback referensi mentah).
          setBaseCanvasUrl(detail.base_canvas_url ?? null);
          setReferenceError(null);
          // Warning non-destruktif (failed/skipped_no_key): toast kuning saja.
          setMetaNotice(detail.meta_ai_warning ?? null);
          // Master view baru dari server (sinkron deterministik backend).
          void refreshViewsFromServer(detail.base_canvas_url ?? null);
        }}
      />
    </section>
  );
}

/** Muat gambar + ukur dimensi natural & bbox alfa terlihat (downscale 64px).
 *
 * Mengembalikan null bila gagal dimuat (CORS/jaringan) — pemanggil wajib
 * fallback aman (tanpa trim, aspek dari spec cm).
 */
async function measureImage(
  url: string,
): Promise<{ naturalW: number; naturalH: number; trim: TrimBox | null; aspect: number | null } | null> {
  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image();
      el.crossOrigin = "anonymous";
      el.onload = () => resolve(el);
      el.onerror = () => reject(new Error("gagal memuat gambar"));
      el.src = url;
    });
    const naturalW = img.naturalWidth;
    const naturalH = img.naturalHeight;
    if (!(naturalW > 0) || !(naturalH > 0)) return null;
    const aspect = naturalW / naturalH;
    const scanW = 64;
    const scanH = Math.max(1, Math.round((64 * naturalH) / naturalW));
    const canvas = document.createElement("canvas");
    canvas.width = scanW;
    canvas.height = scanH;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) return { naturalW, naturalH, trim: null, aspect };
    ctx.drawImage(img, 0, 0, scanW, scanH);
    const trim = alphaTrimBox(
      ctx.getImageData(0, 0, scanW, scanH).data,
      scanW,
      scanH,
    );
    return { naturalW, naturalH, trim, aspect };
  } catch {
    return null;
  }
}

/** Satu frame undo/redo: 2D master + posisi spasial 3D. */
type HistoryEntry = {
  placements: PlacementLike[];
  spatial: SpatialMap;
};

function cloneSpatial(spatial: SpatialMap): SpatialMap {
  const copy: SpatialMap = {};
  for (const [id, pos] of Object.entries(spatial)) copy[id] = { ...pos };
  return copy;
}

function boothOf(project: ProjectDetail) {
  return {
    booth_width_cm: project.booth_width_cm,
    booth_length_cm: project.booth_length_cm,
    booth_height_cm: project.booth_height_cm,
    booth_type: project.booth_type,
  };
}

/** Inisialisasi spatial deterministik untuk placement yang belum punya entri. */
function mergeMissingSpatial(
  list: PlacementLike[],
  prev: SpatialMap,
  views: ViewsState,
  box: { x: number; y: number; width: number; height: number },
): SpatialMap {
  const master = getMasterView(views) ?? "front";
  let changed = false;
  const next: SpatialMap = { ...prev };
  for (const p of list) {
    if (!next[p.id]) {
      next[p.id] = spatialFromMasterPlacement(p, master, box);
      changed = true;
    }
  }
  return changed ? next : prev;
}

function round1(n: number): number {
  return Math.round(n * 10) / 10;
}

function toLike(p: Placement): PlacementLike {
  return {
    id: p.id,
    asset_id: p.asset_id,
    pos_x_px: p.pos_x_px,
    pos_y_px: p.pos_y_px,
    width_px: p.width_px,
    height_px: p.height_px,
    scale_ratio: p.scale_ratio,
    rotation_deg: p.rotation_deg,
    z_index: p.z_index,
    flip_x: p.flip_x,
    is_locked: p.is_locked,
  };
}

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

function fmt(n: number | null | undefined): string {
  return n === null || n === undefined ? "?" : String(n);
}
