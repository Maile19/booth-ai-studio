"use client";

/* Kanvas presisi (react-konva). Hanya berjalan di browser: komponen ini selalu
 * dimuat lewat next/dynamic({ ssr: false }) agar server VPS tidak pernah memanggil
 * node-canvas saat build (lihat docs/04-CANVAS_SPEC.md §1). */

import Konva from "konva";
import { Fragment, forwardRef, useEffect, useImperativeHandle, useMemo, useRef, useState } from "react";
import { Image as KonvaImage, Layer, Line, Rect, Circle, Stage, Text, Transformer } from "react-konva";

import {
  MAJOR_GRID_CM,
  MINOR_GRID_CM,
  LIGHTING_BG,
  SCALE_LOCK_MAX,
  SCALE_LOCK_MIN,
  STAGE_H,
  STAGE_W,
  boothRect,
  clamp,
  containRect,
  pxPerCm,
  openSidesOf,
  sortByZ,
  type BoothDims,
  type PlacementLike,
} from "@/lib/canvas";
import type { ViewId } from "@/lib/viewport-projection";
import { buildLayoutGuide, buildProtectionMask, composeLayers, type ExportMaps } from "@/lib/canvas-export";

export type AssetInfo = {
  id: string;
  name: string;
  imageUrl: string;
};

export type StageHandle = {
  exportMaps: () => Promise<ExportMaps>;
};

type Props = {
  booth: BoothDims;
  placements: PlacementLike[];
  assets: Record<string, AssetInfo>;
  selectedId: string | null;
  displayScale: number;
  showGrid: boolean;
  snapToGrid: boolean;
  lightingPreset: string;
  light_intensity: number;
  light_warmth: number;
  light_ambience: number;
  referenceImageUrl?: string | null;
  /** True bila base adalah hasil generate Meta AI (tampil penuh, bukan overlay redup). */
  isGeneratedBase?: boolean;
  /** Kunci Skala: batasi resize ke aspek + pita 85%–115% ukuran sejati. */
  scaleLock?: boolean;
  /** Viewport aktif; "top" merender footprint denah, bukan cutout berdiri. */
  activeView?: ViewId;
  /** Kalibrasi sejati per placement (null = tak terkalibrasi, bebas). */
  calibrationForPlacement?: (
    p: PlacementLike,
  ) => { lengthCm: number; widthCm: number; heightCm: number; trueW: number; trueH: number } | null;
  onSelect: (id: string | null) => void;
  onChange: (id: string, patch: Partial<PlacementLike>) => void;
  onCommit: () => void;
  onGestureStart: () => void;
};

const imageCache = new Map<string, HTMLImageElement>();

function useImages(urls: string[]): Record<string, HTMLImageElement> {
  const [tick, setTick] = useState(0);
  const key = urls.join("|");

  useEffect(() => {
    let cancelled = false;
    const missing = urls.filter((u) => u && !imageCache.has(u));
    if (missing.length === 0) return;

    let pending = missing.length;
    missing.forEach((url) => {
      const img = new Image();
      img.crossOrigin = "anonymous";
      img.onload = () => {
        imageCache.set(url, img);
        pending -= 1;
        if (pending === 0 && !cancelled) setTick((t) => t + 1);
      };
      img.onerror = () => {
        pending -= 1;
        if (pending === 0 && !cancelled) setTick((t) => t + 1);
      };
      img.src = url;
    });

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  void tick; // memicu render ulang setelah gambar selesai dimuat
  const map: Record<string, HTMLImageElement> = {};
  urls.forEach((u) => {
    const img = imageCache.get(u);
    if (img) map[u] = img;
  });
  return map;
}

const KonvaStage = forwardRef<StageHandle, Props>(function KonvaStage(
  {
    booth,
    placements,
    assets,
    selectedId,
    displayScale,
    showGrid,
    snapToGrid,
    lightingPreset,
    light_intensity,
    light_warmth,
    light_ambience,
    referenceImageUrl,
    isGeneratedBase = false,
    scaleLock = true,
    activeView = "front",
    calibrationForPlacement,
    onSelect,
    onChange,
    onCommit,
    onGestureStart,
  },
  ref,
) {
  const bgLayerRef = useRef<Konva.Layer>(null);
  const assetsLayerRef = useRef<Konva.Layer>(null);
  const overlayLayerRef = useRef<Konva.Layer>(null);
  const trRef = useRef<Konva.Transformer>(null);
  const nodeRefs = useRef<Record<string, Konva.Image | Konva.Rect>>({});
  // Skala-lock dikalibrasi ke cutout berdiri; footprint denah (top) bebas
  // di-resize karena ukurannya dipetakan proporsional ke master.
  const effectiveScaleLock = scaleLock && activeView !== "top";
  const isTopPlan = activeView === "top";

  const palette = LIGHTING_BG[lightingPreset] ?? LIGHTING_BG.expo_bright;
  const box = useMemo(() => boothRect(booth), [booth]);
  const scale = pxPerCm(booth);
  const ordered = useMemo(() => sortByZ(placements), [placements]);
  const urls = useMemo(() => {
    const list = Object.values(assets).map((a) => a.imageUrl);
    if (referenceImageUrl) list.push(referenceImageUrl);
    return list;
  }, [assets, referenceImageUrl]);
  const images = useImages(urls);

  const selected = ordered.find((p) => p.id === selectedId) ?? null;

  useEffect(() => {
    const tr = trRef.current;
    if (!tr) return;
    const node = selectedId ? nodeRefs.current[selectedId] : null;
    if (node && selected && !selected.is_locked) {
      tr.nodes([node]);
      tr.getLayer()?.batchDraw();
    } else {
      tr.nodes([]);
      tr.getLayer()?.batchDraw();
    }
  }, [selectedId, selected, ordered]);

  useImperativeHandle(ref, () => ({
    exportMaps: async () => {
      const overlay = overlayLayerRef.current;
      const bg = bgLayerRef.current;
      const assetsLayer = assetsLayerRef.current;
      if (!bg || !assetsLayer) throw new Error("layer kanvas belum siap");

      overlay?.visible(false);
      overlay?.batchDraw();
      const bgUrl = bg.toDataURL({ pixelRatio: 1 });
      const assetsUrl = assetsLayer.toDataURL({ pixelRatio: 1 });
      overlay?.visible(true);
      overlay?.batchDraw();

      const urlByAsset: Record<string, string> = {};
      Object.entries(assets).forEach(([assetId, info]) => {
        urlByAsset[assetId] = info.imageUrl;
      });

      const [composite, mask] = await Promise.all([
        composeLayers(bgUrl, assetsUrl),
        buildProtectionMask(ordered, urlByAsset),
      ]);
      return { composite, mask, layout: buildLayoutGuide(ordered, booth) };
    },
  }));

  function applyTransform(id: string) {
    const node = nodeRefs.current[id];
    if (!node) return;
    const scaleX = node.scaleX();
    const scaleY = node.scaleY();
    const width = Math.max(8, node.width() * Math.abs(scaleX));
    const height = Math.max(8, node.height() * Math.abs(scaleY));
    node.scaleX(scaleX < 0 ? -1 : 1);
    node.scaleY(scaleY < 0 ? -1 : 1);
    node.width(width);
    node.height(height);
    const base = placements.find((p) => p.id === id);
    onChange(id, {
      pos_x_px: node.x(),
      pos_y_px: node.y(),
      width_px: width,
      height_px: height,
      rotation_deg: node.rotation(),
      scale_ratio: base ? width / Math.max(1, base.width_px / base.scale_ratio) : 1,
    });
    onCommit();
  }

  const gridLines = useMemo(() => {
    if (!showGrid) return { minor: [] as number[][], major: [] as number[][] };
    const minor: number[][] = [];
    const major: number[][] = [];
    const wCm = booth.booth_width_cm;
    const lCm = booth.booth_length_cm;
    for (let cm = 0; cm <= wCm; cm += MINOR_GRID_CM) {
      const x = box.x + cm * scale;
      (cm % MAJOR_GRID_CM === 0 ? major : minor).push([x, box.y, x, box.y + box.height]);
    }
    for (let cm = 0; cm <= lCm; cm += MINOR_GRID_CM) {
      const y = box.y + cm * scale;
      (cm % MAJOR_GRID_CM === 0 ? major : minor).push([box.x, y, box.x + box.width, y]);
    }
    return { minor, major };
  }, [showGrid, booth, box, scale]);

  const refImageNode = referenceImageUrl ? images[referenceImageUrl] : undefined;

  return (
    <div
      style={{
        position: "relative",
        filter: `brightness(${0.6 + clamp(light_intensity / 2, 0, 1) * 0.8}) contrast(${0.85 + clamp(light_warmth, 0, 1) * 0.35}) sepia(${clamp(light_warmth, 0, 1) * 0.25})`,
        transition: "filter 120ms linear",
      }}
    >
    <Stage
      width={STAGE_W * displayScale}
      height={STAGE_H * displayScale}
      scaleX={displayScale}
      scaleY={displayScale}
      onMouseDown={(e) => {
        if (e.target === e.target.getStage()) onSelect(null);
      }}
      onTouchStart={(e) => {
        if (e.target === e.target.getStage()) onSelect(null);
      }}
      className="rounded-xl"
      data-testid="booth-stage"
    >
      {/* 1. BackgroundLayer */}
      <Layer ref={bgLayerRef} listening={false}>
        <Rect x={0} y={0} width={STAGE_W} height={STAGE_H} fill="#0b1220" />
        {/* lantai booth */}
        <Rect x={box.x} y={box.y} width={box.width} height={box.height} fill={palette.floor} />

        {/* Base Referensi Gambar pada BackgroundLayer (contain: jaga aspek, letterbox) */}
        {refImageNode &&
          (() => {
            const fit = containRect(
              refImageNode.naturalWidth,
              refImageNode.naturalHeight,
              box,
            );
            return (
              <KonvaImage
                x={fit.x}
                y={fit.y}
                width={fit.width}
                height={fit.height}
                image={refImageNode}
                opacity={isGeneratedBase ? 1.0 : 0.6}
              />
            );
          })()}

        <Rect
          x={box.x}
          y={box.y}
          width={box.width}
          height={box.height}
          stroke="#475569"
          strokeWidth={1.5}
          dash={[6, 4]}
        />
        <Rect
          x={box.x}
          y={box.y}
          width={box.width}
          height={box.height}
          fillRadialGradientStartPoint={{ x: box.width / 2, y: box.height / 2 }}
          fillRadialGradientEndPoint={{ x: box.width / 2, y: box.height / 2 }}
          fillRadialGradientStartRadius={0}
          fillRadialGradientEndRadius={Math.max(box.width, box.height) * 0.7}
          fillRadialGradientColorStops={[0, palette.glow, 0.55, "rgba(0,0,0,0)", 1, "rgba(0,0,0,0)"]}
          opacity={0.16}
        />
        {/* dinding: hanya sisi yang tertutup sesuai tipe bukaan; sisi bukaan ditandai aksen */}
        {(["top", "bottom", "left", "right"] as const).map((side) => {
          const open = openSidesOf(booth.booth_type).includes(side);
          const thickness = open ? 4 : 12;
          const geom = {
            top: { x: box.x, y: box.y, width: box.width, height: thickness },
            bottom: { x: box.x, y: box.y + box.height - thickness, width: box.width, height: thickness },
            left: { x: box.x, y: box.y, width: thickness, height: box.height },
            right: { x: box.x + box.width - thickness, y: box.y, width: thickness, height: box.height },
          }[side];
          return (
            <Rect
              key={`wall-${side}`}
              {...geom}
              fill={open ? palette.glow : palette.wall}
              opacity={open ? 0.75 : 1}
            />
          );
        })}
        <Text
          x={box.x + 8}
          y={box.y + 14}
          text={`${(booth.booth_width_cm / 100).toFixed(2)} m  x  ${(booth.booth_length_cm / 100).toFixed(2)} m  x  ${(booth.booth_height_cm / 100).toFixed(2)} m`}
          fontSize={16}
          fill="rgba(226,232,240,0.45)"
          fontFamily="monospace"
        />
      </Layer>

      {/* 2. AssetsLayer */}
      <Layer ref={assetsLayerRef}>
        {ordered.map((p) => {
          const info = assets[p.asset_id];
          const img = info ? images[info.imageUrl] : undefined;
          const registerNode = (node: Konva.Image | Konva.Rect | null) => {
            if (node) nodeRefs.current[p.id] = node;
            else delete nodeRefs.current[p.id];
          };
          const handleDragEnd = (e: Konva.KonvaEventObject<DragEvent>) => {
            let x = e.target.x();
            let y = e.target.y();
            if (snapToGrid) {
              x = box.x + Math.round((x - box.x) / (MINOR_GRID_CM * scale)) * MINOR_GRID_CM * scale;
              y = box.y + Math.round((y - box.y) / (MINOR_GRID_CM * scale)) * MINOR_GRID_CM * scale;
              e.target.position({ x, y });
            }
            onChange(p.id, {
              pos_x_px: clamp(x, -2000, STAGE_W),
              pos_y_px: clamp(y, -2000, STAGE_H),
            });
            onCommit();
          };
          const gestureProps = {
            x: p.pos_x_px,
            y: p.pos_y_px,
            width: p.width_px,
            height: p.height_px,
            rotation: p.rotation_deg,
            draggable: !p.is_locked,
            onMouseDown: () => onSelect(p.id),
            onTap: () => onSelect(p.id),
            onTransformStart: () => {
              if (!p.is_locked) onGestureStart();
            },
            onDragStart: () => {
              if (!p.is_locked) onGestureStart();
              onSelect(p.id);
            },
            onDragEnd: handleDragEnd,
            onTransformEnd: () => applyTransform(p.id),
          };
          // Denah atas: footprint persegi + label/panah di overlay (bukan cutout).
          if (isTopPlan) {
            const isSelected = p.id === selectedId;
            return (
              <Rect
                key={p.id}
                ref={registerNode}
                {...gestureProps}
                fill={isSelected ? "rgba(56,189,248,0.35)" : "rgba(56,189,248,0.18)"}
                stroke={isSelected ? "#38bdf8" : "rgba(125,211,252,0.7)"}
                strokeWidth={isSelected ? 2 : 1}
                cornerRadius={3}
              />
            );
          }
          return (
            <KonvaImage
              key={p.id}
              ref={registerNode}
              image={img}
              {...gestureProps}
              scaleX={p.flip_x ? -1 : 1}
              offsetX={p.flip_x ? p.width_px : 0}
              opacity={1}
            />
          );
        })}
        <Transformer
          ref={trRef}
          rotateEnabled
          flipEnabled={false}
          keepRatio={effectiveScaleLock}
          enabledAnchors={
            effectiveScaleLock
              ? ["top-left", "top-right", "bottom-left", "bottom-right"]
              : undefined
          }
          anchorSize={9}
          anchorStroke="#38bdf8"
          anchorFill="#0b1220"
          borderStroke="#38bdf8"
          borderDash={[4, 3]}
          boundBoxFunc={(oldBox, newBox) => {
            if (newBox.width < 16 || newBox.height < 16) return oldBox;
            if (!effectiveScaleLock) return newBox;
            // Jepit ke pita 85%–115% ukuran sejati (rasio tak-pendimensian
            // sehingga imun terhadap skala absolut stage).
            const node = selectedId ? nodeRefs.current[selectedId] : undefined;
            const placement = placements.find((p) => p.id === selectedId);
            const cal = placement && calibrationForPlacement
              ? calibrationForPlacement(placement)
              : null;
            if (!node || !placement || !cal || cal.trueW <= 0) return newBox;
            const rotated = Math.abs(((node.rotation() % 180) + 180) % 180);
            if (rotated > 0.5 && rotated < 179.5) return newBox; // AABB rotasi tak eksak
            const currentRatio = node.width() / Math.max(1, cal.trueW);
            const nextRatio =
              currentRatio * (newBox.width / Math.max(1, oldBox.width));
            if (nextRatio < SCALE_LOCK_MIN || nextRatio > SCALE_LOCK_MAX) {
              return oldBox; // snap-back: di luar toleransi fisik
            }
            return newBox;
          }}
        />
      </Layer>

      {/* 3. OverlayUILayer (tidak ikut ekspor) */}
      <Layer ref={overlayLayerRef} listening={false}>
        {gridLines.minor.map((pts, i) => (
          <Line key={`mi-${i}`} points={pts} stroke="rgba(148,163,184,0.18)" strokeWidth={1} />
        ))}
        {gridLines.major.map((pts, i) => (
          <Line key={`ma-${i}`} points={pts} stroke="rgba(148,163,184,0.38)" strokeWidth={1} />
        ))}
        {/* penggaris metrik */}
        <Line points={[box.x, box.y - 8, box.x + box.width, box.y - 8]} stroke="#475569" strokeWidth={1} />
        {Array.from({ length: Math.floor(booth.booth_width_cm / MAJOR_GRID_CM) + 1 }, (_, i) => (
          <Text
            key={`rt-${i}`}
            x={box.x + i * MAJOR_GRID_CM * scale - 12}
            y={box.y - 24}
            text={`${(i * MAJOR_GRID_CM) / 100}m`}
            fontSize={11}
            fill="#94a3b8"
            fontFamily="monospace"
          />
        ))}
        {ordered
          .filter((p) => p.is_locked)
          .map((p) => (
            <Text
              key={`lock-${p.id}`}
              x={p.pos_x_px + p.width_px - 16}
              y={p.pos_y_px + 2}
              text="LOCK"
              fontSize={10}
              fontStyle="bold"
              fill="#fbbf24"
              fontFamily="monospace"
            />
          ))}
        {/* label + panah hadap-depan untuk footprint denah (top) */}
        {isTopPlan &&
          ordered.map((p) => {
            const label = (assets[p.asset_id]?.name ?? "aset").slice(0, 16);
            const arrowX = p.pos_x_px + p.width_px / 2;
            const arrowY = p.pos_y_px + p.height_px;
            return (
              <Fragment key={`top-${p.id}`}>
                <Text
                  x={p.pos_x_px + 3}
                  y={p.pos_y_px + 3}
                  text={label}
                  fontSize={10}
                  fill="#e0f2fe"
                  fontFamily="monospace"
                />
                <Line
                  points={[arrowX - 5, arrowY - 2, arrowX + 5, arrowY - 2, arrowX, arrowY + 7]}
                  closed
                  fill="#7dd3fc"
                  stroke="#7dd3fc"
                  strokeWidth={1}
                />
              </Fragment>
            );
          })}
        {selected &&
          (() => {
            const cal = calibrationForPlacement ? calibrationForPlacement(selected) : null;
            const pxLine = `${Math.round(selected.pos_x_px)},${Math.round(selected.pos_y_px)} · ${Math.round(selected.width_px)}x${Math.round(selected.height_px)} px`;
            const cmLine = cal
              ? `${cal.lengthCm}×${cal.widthCm}×${cal.heightCm} cm · ${Math.round((selected.width_px / Math.max(1, cal.trueW)) * 100)}%`
              : null;
            return (
              <Text
                x={selected.pos_x_px}
                y={selected.pos_y_px - (cmLine ? 30 : 16)}
                text={cmLine ? `${cmLine}\n${pxLine}` : pxLine}
                fontSize={11}
                fill="#7dd3fc"
                fontFamily="monospace"
              />
            );
          })()}
      </Layer>

      {/* 4. LightingOverlayLayer (non-interactive, di atas grid & HUD) */}
      <Layer listening={false}>
        <Rect
          x={0}
          y={0}
          width={STAGE_W}
          height={STAGE_H}
          fill={warmColor(light_warmth)}
          opacity={0.08 + clamp(light_warmth, 0, 1) * 0.14}
        />
        <Rect
          x={0}
          y={0}
          width={STAGE_W}
          height={STAGE_H}
          fill={ambienceColor(light_ambience)}
          opacity={0.05 + clamp(light_ambience, 0, 1) * 0.1}
        />
        <Circle
          x={STAGE_W / 2}
          y={STAGE_H / 2}
          radius={STAGE_W * 0.42}
          fill={spotColor(light_intensity)}
          opacity={0.1 + clamp(light_intensity, 0, 2) * 0.06}
        />
      </Layer>
    </Stage>
    </div>
  );
});

function warmColor(warmth: number): string {
  return warmth > 0.5 ? "#f59e0b" : "#38bdf8";
}

function ambienceColor(ambience: number): string {
  return ambience > 0.5 ? "#8b5cf6" : "#334155";
}

function spotColor(intensity: number): string {
  return intensity > 1 ? "#ffffff" : "#93c5fd";
}

export default KonvaStage;
