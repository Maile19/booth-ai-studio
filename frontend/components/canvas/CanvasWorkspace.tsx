"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  apiSend,
  exportProjectPdf,
  updateProjectLighting,
  type Asset,
  type LightingPreset,
  type Placement,
  type ProjectDetail,
} from "@/lib/api";
import {
  MINOR_GRID_CM,
  STAGE_H,
  STAGE_W,
  boothRect,
  initialSize,
  nextTopZ,
  pxPerCm,
  renormalizeZ,
  sortByZ,
  type PlacementLike,
} from "@/lib/canvas";
import { AIRenderStudioPanel } from "../AIRenderStudioPanel";
import { ReferenceSelectorModal } from "@/components/ReferenceSelectorModal";
import { dataUrlToBlob, downloadDataUrl, type ExportMaps } from "@/lib/canvas-export";
import type { AssetInfo, StageHandle } from "@/components/canvas/KonvaStage";
import { LightingPanel } from "@/components/canvas/LightingPanel";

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
};

type SaveState = "idle" | "dirty" | "saving" | "saved" | "error";

const NUDGE_STEPS = [1, 2, 10] as const;

export default function CanvasWorkspace({ project, assets, initialPlacements }: Props) {
  const [placements, setPlacements] = useState<PlacementLike[]>(
    sortByZ(initialPlacements.map(toLike)),
  );
  const [selectedId, setSelectedId] = useState<string | null>(null);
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
  const [histVer, setHistVer] = useState(0);
  const [histSize, setHistSize] = useState({ past: 0, future: 0 });
  const [stageWidth, setStageWidth] = useState(880);
  const [referenceImageUrl, setReferenceImageUrl] = useState<string | null>(
    project.reference_image_url ?? null,
  );
  const [referenceOpen, setReferenceOpen] = useState(false);

  const stageRef = useRef<StageHandle>(null);
  const past = useRef<PlacementLike[][]>([]);
  const future = useRef<PlacementLike[][]>([]);
  const dirty = useRef<Set<string>>(new Set());
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const placementsRef = useRef(placements);
  const presetRef = useRef(preset);

  useEffect(() => {
    placementsRef.current = placements;
  }, [placements]);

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
  const displayScale = Math.min(1, stageWidth / STAGE_W);

  /* ---------- ukuran stage responsif (tanpa mengubah koordinat) ---------- */
  useEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width ?? 0;
      if (w > 0) setStageWidth(Math.min(1024, Math.max(320, w)));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  /* ---------- autosave (debounce 400 ms) ---------- */
  const flush = useCallback(async () => {
    const ids = [...dirty.current];
    if (ids.length === 0) return;
    dirty.current.clear();
    setSaveState("saving");
    try {
      const current = placementsRef.current;
      for (const id of ids) {
        const p = current.find((item) => item.id === id);
        if (!p) continue;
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
      }
      await apiSend("PUT", `/projects/${project.id}/canvas-state`, {
        canvas_json_state: JSON.stringify({ version: 1, placements: current }),
        lighting_preset: presetRef.current,
        light_intensity: lightIntensity,
        light_warmth: lightWarmth,
        light_ambience: lightAmbience,
      });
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

  /* ---------- history ---------- */
  const snapshot = useCallback(() => {
    past.current.push(placementsRef.current.map((p) => ({ ...p })));
    if (past.current.length > 30) past.current.shift();
    future.current = [];
    setHistVer((v) => v + 1);
    setHistSize({ past: past.current.length, future: 0 });
  }, []);

  const undo = useCallback(() => {
    const prev = past.current.pop();
    if (!prev) return;
    future.current.push(placementsRef.current.map((p) => ({ ...p })));
    setPlacements(prev);
    prev.forEach((p) => dirty.current.add(p.id));
    scheduleSave();
    setHistVer((v) => v + 1);
    setHistSize({ past: past.current.length, future: future.current.length });
  }, [scheduleSave]);

  const redo = useCallback(() => {
    const next = future.current.pop();
    if (!next) return;
    past.current.push(placementsRef.current.map((p) => ({ ...p })));
    setPlacements(next);
    next.forEach((p) => dirty.current.add(p.id));
    scheduleSave();
    setHistVer((v) => v + 1);
    setHistSize({ past: past.current.length, future: future.current.length });
  }, [scheduleSave]);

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

  const addAsset = useCallback(
    async (asset: Asset, dropX?: number, dropY?: number) => {
      const box = boothRect(booth);
      const size = initialSize(
        {
          dim_length_cm: asset.dim_length_cm,
          dim_width_cm: asset.dim_width_cm,
          dim_height_cm: asset.dim_height_cm,
        },
        booth,
      );
      const x = dropX ?? box.x + box.width / 2 - size.width / 2;
      const y = dropY ?? box.y + box.height / 2 - size.height / 2;
      try {
        const created = await apiSend<Placement>("POST", `/projects/${project.id}/placements`, {
          asset_id: asset.id,
          pos_x_px: Math.round(x * 10) / 10,
          pos_y_px: Math.round(y * 10) / 10,
          width_px: Math.round(size.width * 10) / 10,
          height_px: Math.round(size.height * 10) / 10,
          z_index: nextTopZ(placementsRef.current),
        });
        if (!created) return;
        snapshot();
        setPlacements((prev) => sortByZ([...prev, toLike(created)]));
        setSelectedId(created.id);
        setSaveState("saved");
        setError(null);
      } catch (err) {
        setError(err instanceof Error ? err.message : "gagal menambah aset");
      }
    },
    [booth, project.id, snapshot],
  );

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
      dirty.current.delete(id);
      setSelectedId(null);
      try {
        await apiSend("DELETE", `/projects/${project.id}/placements/${id}`);
        setSaveState("saved");
      } catch (err) {
        setError(err instanceof Error ? err.message : "gagal menghapus");
      }
    },
    [project.id, snapshot],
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
        setPlacements((prev) => sortByZ([...prev, toLike(created)]));
        setSelectedId(created.id);
      } catch (err) {
        setError(err instanceof Error ? err.message : "gagal menduplikat");
      }
    },
    [project.id, snapshot],
  );

  const nudge = useCallback(
    (dx: number, dy: number, step: number) => {
      if (!selected || selected.is_locked) return;
      snapshot();
      update(
        selected.id,
        { pos_x_px: selected.pos_x_px + dx * step, pos_y_px: selected.pos_y_px + dy * step },
        { save: true },
      );
    },
    [selected, snapshot, update],
  );

  const changeLayer = useCallback(
    (dir: "front" | "forward" | "backward" | "back") => {
      if (!selected) return;
      snapshot();
      const ordered = sortByZ(placementsRef.current);
      const index = ordered.findIndex((p) => p.id === selected.id);
      if (index < 0) return;
      const swap = (target: number) => {
        if (target < 0 || target >= ordered.length) return;
        const a = ordered[index];
        const b = ordered[target];
        ordered[index] = b;
        ordered[target] = a;
      };
      if (dir === "front") swap(ordered.length - 1);
      else if (dir === "back") swap(0);
      else if (dir === "forward") swap(Math.min(ordered.length - 1, index + 1));
      else swap(Math.max(0, index - 1));

      const normalized = renormalizeZ(ordered);
      setPlacements(normalized);
      normalized.forEach((p) => dirty.current.add(p.id));
      scheduleSave();
    },
    [scheduleSave, selected, snapshot],
  );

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
      void addAsset(asset, sx, sy);
    },
    [addAsset, assetById, displayScale],
  );

  const scale = pxPerCm(booth);

  return (
    <section className="mt-8 grid gap-5 lg:grid-cols-[minmax(0,1fr)_320px]">
      {/* ---- kolom kiri: toolbar + kanvas + daftar aset ---- */}
      <div className="flex min-w-0 flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-800 bg-slate-900/40 px-3 py-2">
          <button
            type="button"
            onClick={undo}
            disabled={histSize.past === 0}
            className="rounded-lg border border-slate-700 px-2.5 py-1.5 text-[11px] text-slate-300 disabled:opacity-35"
            title="Ctrl+Z"
          >
            ↶ Undo
          </button>
          <button
            type="button"
            onClick={redo}
            disabled={histSize.future === 0}
            className="rounded-lg border border-slate-700 px-2.5 py-1.5 text-[11px] text-slate-300 disabled:opacity-35"
            title="Ctrl+Shift+Z / Ctrl+Y"
          >
            Redo ↷
          </button>
          <span className="mx-1 h-4 w-px bg-slate-800" />
          <label className="flex items-center gap-1.5 text-[11px] text-slate-300">
            <input type="checkbox" checked={showGrid} onChange={(e) => setShowGrid(e.target.checked)} />
            Grid
          </label>
          <label className="flex items-center gap-1.5 text-[11px] text-slate-300">
            <input type="checkbox" checked={snapToGrid} onChange={(e) => setSnapToGrid(e.target.checked)} />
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
            <button
              type="button"
              onClick={() => void flush()}
              className="rounded-lg border border-slate-700 px-2.5 py-1.5 text-slate-300"
            >
              Simpan
            </button>
            <button
              type="button"
              onClick={() => void downloadPdf()}
              disabled={exporting}
              className="rounded-lg border border-sky-500/40 px-3 py-1.5 font-semibold text-sky-200 disabled:opacity-60"
            >
              {exporting ? "Mengunduh PDF…" : "Export PDF Layout Sheet"}
            </button>
            <button
              type="button"
              onClick={() => void runExport()}
              disabled={exporting}
              className="rounded-lg bg-sky-500 px-3 py-1.5 font-semibold text-slate-950 disabled:opacity-60"
            >
              {exporting ? "Mengekspor…" : "Preview 3 Peta Ekspor"}
            </button>
          </span>
        </div>

        <div
          ref={boxRef}
          onDragOver={(e) => e.preventDefault()}
          onDrop={handleDrop}
          className="mx-auto overflow-hidden rounded-xl border border-slate-800 bg-slate-950"
          style={{ width: Math.round(STAGE_W * displayScale) }}
        >
          <KonvaStage
            ref={stageRef}
            booth={booth}
            placements={placements}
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
            onChange={(id, patch) => update(id, patch, { save: false })}
            onCommit={scheduleSave}
            onGestureStart={snapshot}
            referenceImageUrl={referenceImageUrl}
          />
        </div>

        {error && <div className="mx-auto mt-2 w-full rounded-lg bg-red-500/10 px-3 py-2 text-[11px] text-red-300">{error}</div>}

        <div className="mx-auto mt-3 w-full max-w-3xl">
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

        {/* ---- Background referensi aktif (BackgroundLayer) ---- */}
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-800 bg-slate-900/40 px-3 py-2 text-[11px]">
          <span className="uppercase tracking-wider text-slate-400">Background referensi</span>
          {referenceImageUrl ? (
            <>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={referenceImageUrl}
                alt="Referensi aktif"
                className="h-8 w-12 rounded border border-slate-700 object-cover"
              />
              <button
                type="button"
                onClick={() => setReferenceOpen(true)}
                className="rounded border border-sky-700 px-2 py-1 text-[10px] font-semibold text-sky-300 hover:bg-sky-500/10"
              >
                Ganti
              </button>
              <span className="ml-auto font-mono text-[10px] text-slate-500">
                BackgroundLayer · opacity 0.6 · tersimpan di proyek
              </span>
            </>
          ) : (
            <>
              <span className="text-slate-500">Belum ada — pilih referensi di galeri.</span>
              <button
                type="button"
                onClick={() => setReferenceOpen(true)}
                className="rounded border border-sky-700 px-2 py-1 text-[10px] font-semibold text-sky-300 hover:bg-sky-500/10"
              >
                Pilih Referensi
              </button>
            </>
          )}
        </div>

        {error && (
          <div className="rounded-xl border border-red-900/60 bg-red-950/40 px-4 py-2.5 text-xs text-red-200">
            {error}
          </div>
        )}

        <div className="rounded-xl border border-slate-800 bg-slate-900/30 p-4">
          <h3 className="text-[11px] uppercase tracking-widest text-slate-400">
            Aset siap ditempatkan · {assets.length}
          </h3>
          <p className="mt-1 text-[11px] text-slate-500">
            Klik “+ Kanvas” atau tarik kartu ke area kanvas. Skala awal memakai dimensi fisik asli
            ({scale.toFixed(2)} px/cm).
          </p>
          <ul className="mt-3 grid gap-2 sm:grid-cols-2">
            {assets.map((asset) => (
              <li
                key={asset.id}
                draggable
                onDragStart={(e) => e.dataTransfer.setData("text/asset-id", asset.id)}
                className="flex items-center gap-3 rounded-lg border border-slate-800 bg-slate-950/60 p-2"
              >
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={asset.nobg_png_url || asset.original_url}
                  alt={asset.name}
                  className="h-10 w-10 shrink-0 rounded border border-slate-800 bg-slate-900 object-contain"
                />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs text-slate-200">{asset.name}</p>
                  <p className="font-mono text-[10px] text-slate-500">
                    {asset.dim_length_cm}×{asset.dim_width_cm}×{asset.dim_height_cm} cm
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => void addAsset(asset)}
                  className="rounded border border-sky-700 px-2 py-1 text-[10px] font-semibold text-sky-300 hover:bg-sky-500/10"
                >
                  + Kanvas
                </button>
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
          onLightingPresetChange={pickLighting}
          onExportMaps={runExport}
        />
      </div>

      {/* ---- kolom kanan: inspector ---- */}
      <aside className="flex flex-col gap-3 rounded-xl border border-slate-800 bg-slate-900/40 p-4">
        <div className="flex items-center justify-between">
          <h2 className="text-[11px] uppercase tracking-widest text-slate-400">Inspector</h2>
          <span className="font-mono text-[10px] text-slate-500">
            {placements.length} item · {selected ? `z${selected.z_index}` : "—"}
          </span>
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
                      update(selected.id, { [key]: value } as Partial<PlacementLike>, { history: true });
                    }}
                    className="rounded-lg border border-slate-800 bg-slate-950 px-2 py-1.5 font-mono text-xs text-slate-100 outline-none focus:border-sky-600 disabled:opacity-50"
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
                    <button
                      key={step}
                      type="button"
                      onClick={() => setNudgeStep(step)}
                      className={`rounded border px-1.5 py-1 font-mono text-[10px] ${
                        nudgeStep === step
                          ? "border-sky-500 text-sky-300"
                          : "border-slate-700 text-slate-400"
                      }`}
                    >
                      {step}px
                    </button>
                  ))}
                  <button
                    type="button"
                    disabled={selected.is_locked}
                    onClick={() => nudge(0, -1, nudgeStep)}
                    className="col-start-2 rounded border border-slate-700 py-1 text-[10px] text-slate-300 disabled:opacity-40"
                  >
                    ↑
                  </button>
                  <button
                    type="button"
                    disabled={selected.is_locked}
                    onClick={() => nudge(-1, 0, nudgeStep)}
                    className="rounded border border-slate-700 py-1 text-[10px] text-slate-300 disabled:opacity-40"
                  >
                    ←
                  </button>
                  <button
                    type="button"
                    disabled={selected.is_locked}
                    onClick={() => nudge(0, 1, nudgeStep)}
                    className="rounded border border-slate-700 py-1 text-[10px] text-slate-300 disabled:opacity-40"
                  >
                    ↓
                  </button>
                  <button
                    type="button"
                    disabled={selected.is_locked}
                    onClick={() => nudge(1, 0, nudgeStep)}
                    className="rounded border border-slate-700 py-1 text-[10px] text-slate-300 disabled:opacity-40"
                  >
                    →
                  </button>
                </div>
                <p className="text-[10px] leading-tight text-slate-500">
                  step {nudgeStep}px
                  <br />
                  {selected.pos_x_px.toFixed(1)}, {selected.pos_y_px.toFixed(1)}
                </p>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-1.5">
              <button type="button" onClick={() => changeLayer("front")} className={btnGhost}>
                Bring to Front
              </button>
              <button type="button" onClick={() => changeLayer("forward")} className={btnGhost}>
                Bring Forward
              </button>
              <button type="button" onClick={() => changeLayer("backward")} className={btnGhost}>
                Send Backward
              </button>
              <button type="button" onClick={() => changeLayer("back")} className={btnGhost}>
                Send to Back
              </button>
            </div>

            <div className="grid grid-cols-2 gap-1.5">
              <button
                type="button"
                onClick={() => update(selected.id, { flip_x: !selected.flip_x }, { history: true })}
                className={btnGhost}
              >
                {selected.flip_x ? "Unflip" : "Flip Horizontal"}
              </button>
              <button
                type="button"
                onClick={() => update(selected.id, { is_locked: !selected.is_locked }, { history: true })}
                className={`rounded-lg border px-2 py-1.5 text-[11px] ${
                  selected.is_locked
                    ? "border-amber-600 bg-amber-500/10 text-amber-300"
                    : "border-slate-700 text-slate-300"
                }`}
              >
                {selected.is_locked ? "🔒 Terkunci" : "Lock Position"}
              </button>
              <button type="button" onClick={() => void duplicate(selected.id)} className={btnGhost}>
                Duplikat
              </button>
              <button
                type="button"
                disabled={selected.is_locked}
                onClick={() => void removePlacement(selected.id)}
                className="rounded-lg border border-red-900 px-2 py-1.5 text-[11px] text-red-300 disabled:opacity-40"
              >
                Hapus
              </button>
            </div>
          </>
        )}

        <div className="mt-auto border-t border-slate-800 pt-3 text-[10px] leading-relaxed text-slate-500">
          Stage virtual {STAGE_W}×{STAGE_H}px · skala {scale.toFixed(2)} px/cm · grid minor{" "}
          {MINOR_GRID_CM}cm
          <br />
          Versi riwayat: {histVer}
        </div>
      </aside>

      {/* ---- modal preview 3 peta ---- */}
      {maps && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/85 p-4">
          <div className="max-h-[90vh] w-full max-w-5xl overflow-y-auto rounded-2xl border border-slate-800 bg-slate-900 p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-100">Preview 3 Peta Ekspor</h2>
              <button
                type="button"
                onClick={() => setMaps(null)}
                className="rounded-lg border border-slate-700 px-3 py-1 text-xs text-slate-300"
              >
                Tutup
              </button>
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
                    <button
                      type="button"
                      onClick={() => downloadDataUrl(url, label)}
                      className="rounded border border-sky-700 px-2 py-1 text-[10px] text-sky-300"
                    >
                      Unduh
                    </button>
                  </figcaption>
                  <button
                    type="button"
                    onClick={() => {
                      void navigator.clipboard?.write([
                        new ClipboardItem({ "image/png": dataUrlToBlob(url) }),
                      ]);
                    }}
                    className="text-[10px] text-slate-500 hover:text-slate-300"
                  >
                    salin ke clipboard
                  </button>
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
        onClose={() => setReferenceOpen(false)}
        onApplied={(url) => setReferenceImageUrl(url)}
      />
    </section>
  );
}

const btnGhost =
  "rounded-lg border border-slate-700 px-2 py-1.5 text-[11px] text-slate-300 hover:border-slate-500";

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
