import { describe, expect, it } from "vitest";

import {
  BOOTH_VISUAL_HEIGHT_RATIO,
  alphaTrimBox,
  clampToScaleBand,
  containRect,
  perspectiveFactorAtY,
  renormalizeZ,
  reorderLayer,
  sortByZ,
  trueNodeSize,
  visualPxPerCm,
} from "./canvas";

type Item = {
  id: string;
  z_index: number;
  is_locked?: boolean;
};

function makeItems(): Item[] {
  return [
    { id: "A", z_index: 1 },
    { id: "B", z_index: 2 },
    { id: "C", z_index: 3 },
  ];
}

describe("sortByZ", () => {
  it("mengurutkan ascending berdasarkan z_index (termasuk celah angka) tanpa memutasi input", () => {
    const input: Item[] = [
      { id: "C", z_index: 30 },
      { id: "A", z_index: 2 },
      { id: "B", z_index: 15 },
    ];
    const snapshot = input.map((item) => ({ ...item }));

    const sorted = sortByZ(input);

    expect(sorted.map((item) => item.id)).toEqual(["A", "B", "C"]);
    expect(sorted).not.toBe(input);
    expect(input).toEqual(snapshot);
  });
});

describe("renormalizeZ (regression b09d508)", () => {
  it("menetapkan z_index 1..N sesuai urutan array input walau z_index lama berlawanan", () => {
    const input: Item[] = [
      { id: "B", z_index: 20 },
      { id: "C", z_index: 30 },
      { id: "A", z_index: 5 },
    ];
    const snapshot = input.map((item) => ({ ...item }));

    const normalized = renormalizeZ(input);

    expect(normalized).toEqual([
      { id: "B", z_index: 1 },
      { id: "C", z_index: 2 },
      { id: "A", z_index: 3 },
    ]);
    // Pastikan tidak memutasi array maupun objek input.
    expect(input).toEqual(snapshot);
  });
});

describe("reorderLayer", () => {
  it("front menggeser item bawah/tengah ke paling atas secara berurutan (bukan swap ujung)", () => {
    const input = makeItems();
    const fromBottom = reorderLayer(input, "A", "front");
    expect(fromBottom).toEqual([
      { id: "B", z_index: 1 },
      { id: "C", z_index: 2 },
      { id: "A", z_index: 3 },
    ]);

    const fromMiddle = reorderLayer(makeItems(), "B", "front");
    expect(fromMiddle).toEqual([
      { id: "A", z_index: 1 },
      { id: "C", z_index: 2 },
      { id: "B", z_index: 3 },
    ]);
    expect(input).toEqual(makeItems());
  });

  it("back menggeser item atas/tengah ke paling bawah secara berurutan", () => {
    const fromTop = reorderLayer(makeItems(), "C", "back");
    expect(fromTop).toEqual([
      { id: "C", z_index: 1 },
      { id: "A", z_index: 2 },
      { id: "B", z_index: 3 },
    ]);

    const fromMiddle = reorderLayer(makeItems(), "B", "back");
    expect(fromMiddle).toEqual([
      { id: "B", z_index: 1 },
      { id: "A", z_index: 2 },
      { id: "C", z_index: 3 },
    ]);
  });

  it("forward dan backward menukar satu tingkat dengan tetangga langsung dan no-op di batas", () => {
    expect(reorderLayer(makeItems(), "A", "forward")).toEqual([
      { id: "B", z_index: 1 },
      { id: "A", z_index: 2 },
      { id: "C", z_index: 3 },
    ]);
    expect(reorderLayer(makeItems(), "C", "backward")).toEqual([
      { id: "A", z_index: 1 },
      { id: "C", z_index: 2 },
      { id: "B", z_index: 3 },
    ]);

    // Batas atas dan batas bawah: aman no-op.
    expect(reorderLayer(makeItems(), "C", "forward")).toEqual(makeItems());
    expect(reorderLayer(makeItems(), "A", "backward")).toEqual(makeItems());
    expect(reorderLayer(makeItems(), "C", "front")).toEqual(makeItems());
    expect(reorderLayer(makeItems(), "A", "back")).toEqual(makeItems());
  });

  it("memblokir seluruh aksi saat item target is_locked: true", () => {
    const lockedItems: Item[] = [
      { id: "A", z_index: 10 },
      { id: "B", z_index: 20, is_locked: true },
      { id: "C", z_index: 30 },
    ];
    const snapshot = lockedItems.map((item) => ({ ...item }));

    for (const action of ["front", "forward", "backward", "back"] as const) {
      const result = reorderLayer(lockedItems, "B", action);
      expect(result).toEqual(snapshot);
    }
    expect(lockedItems).toEqual(snapshot);
  });

  it("menangani targetId tidak ditemukan dan array 1 item sebagai no-op aman", () => {
    const items = makeItems();
    expect(reorderLayer(items, "MISSING", "front")).toEqual(items);

    const single: Item[] = [{ id: "ONLY", z_index: 5 }];
    for (const action of ["front", "forward", "backward", "back"] as const) {
      expect(reorderLayer(single, "ONLY", action)).toEqual([{ id: "ONLY", z_index: 5 }]);
    }
  });
});

describe("containRect", () => {
  const box = { x: 82, y: 20, width: 860, height: 728 };

  it("landscape 16:9 memenuhi lebar kotak dan terpusat vertikal (letterbox atas-bawah)", () => {
    const fit = containRect(1792, 1024, box);
    expect(fit.width).toBeCloseTo(860, 6);
    expect(fit.height).toBeCloseTo(860 * (1024 / 1792), 6);
    expect(fit.x).toBeCloseTo(82, 6);
    expect(fit.y).toBeCloseTo(20 + (728 - fit.height) / 2, 6);
    // Aspek gambar utuh (tidak ter-stretch).
    expect(fit.width / fit.height).toBeCloseTo(1792 / 1024, 9);
  });

  it("portrait memenuhi tinggi kotak dan terpusat horizontal (pillarbox kiri-kanan)", () => {
    const fit = containRect(768, 1024, box);
    expect(fit.height).toBeCloseTo(728, 6);
    expect(fit.width).toBeCloseTo(728 * (768 / 1024), 6);
    expect(fit.x).toBeCloseTo(82 + (860 - fit.width) / 2, 6);
    expect(fit.y).toBeCloseTo(20, 6);
    expect(fit.width / fit.height).toBeCloseTo(768 / 1024, 9);
  });

  it("square memakai sisi terpendek kotak dan terpusat di kedua sumbu", () => {
    const fit = containRect(1024, 1024, box);
    expect(fit.width).toBeCloseTo(728, 6);
    expect(fit.height).toBeCloseTo(728, 6);
    expect(fit.x).toBeCloseTo(82 + (860 - 728) / 2, 6);
    expect(fit.y).toBeCloseTo(20, 6);
  });

  it("dimensi tidak valid (nol/negatif/NaN) fallback aman ke seluruh kotak", () => {
    for (const [w, h] of [
      [0, 1024],
      [1024, 0],
      [-50, 100],
      [100, -1],
      [Number.NaN, 1024],
      [1024, Number.NaN],
    ]) {
      expect(containRect(w, h, box)).toEqual(box);
    }
  });
});

describe("physical scale calibration", () => {
  const booth3x3x25 = {
    booth_width_cm: 300,
    booth_length_cm: 300,
    booth_height_cm: 250,
    booth_type: "inline",
  };
  const booth3x3x30 = { ...booth3x3x25, booth_height_cm: 300 };
  const booth6x3x30 = {
    booth_width_cm: 600,
    booth_length_cm: 300,
    booth_height_cm: 300,
    booth_type: "peninsula",
  };
  // Foto 16:9 (860×483) hasil contain ke kotak booth.
  const PHOTO_H = 483;

  const SIGNAGE = { dim_length_cm: 55, dim_width_cm: 70, dim_height_cm: 160 };
  const SOFA = { dim_length_cm: 120, dim_width_cm: 50, dim_height_cm: 50 };
  const CHAIR = { dim_length_cm: 50, dim_width_cm: 45, dim_height_cm: 95 };

  it("jangkar visual: 68% tinggi foto ↔ tinggi booth (cm)", () => {
    expect(BOOTH_VISUAL_HEIGHT_RATIO).toBe(0.68);
    // 483 × 0.68 / 250 ≈ 1.3138 px/cm pada 3×3×2.5 m.
    expect(visualPxPerCm(PHOTO_H, booth3x3x25)).toBeCloseTo(1.3138, 3);
    // 483 × 0.68 / 300 ≈ 1.0948 px/cm pada booth 3.0 m.
    expect(visualPxPerCm(PHOTO_H, booth3x3x30)).toBeCloseTo(1.0948, 3);
    // Jangkar tinggi: lebar booth tidak mengubah skala vertikal.
    expect(visualPxPerCm(PHOTO_H, booth6x3x30)).toBeCloseTo(
      visualPxPerCm(PHOTO_H, booth3x3x30),
      9,
    );
  });

  it("fallback kotak abstrak bila foto belum termuat", () => {
    expect(visualPxPerCm(null, booth3x3x25)).toBeCloseTo(860 / 300, 9);
    expect(visualPxPerCm(null, booth6x3x30)).toBeCloseTo(860 / 600, 9);
    expect(visualPxPerCm(0, booth3x3x25)).toBeCloseTo(860 / 300, 9);
  });

  it("signage 160 cm → siluet terlihat ~210 px (64% interior) di 3×3×2.5 m", () => {
    const scale = visualPxPerCm(PHOTO_H, booth3x3x25);
    // Trim terukur signage: 66% lebar × 93% tinggi; PNG 447×447 (aspek 1.0).
    const node = trueNodeSize(SIGNAGE, scale, { wRatio: 0.66, hRatio: 0.93 }, 1.0);
    expect(node.height).toBeCloseTo(226.0, 0);
    expect(node.width / node.height).toBeCloseTo(1.0, 6);
    // Siluet terlihat (setelah padding) tepat setinggi spec.
    expect(node.height * 0.93).toBeCloseTo(160 * scale, 0);
    expect(node.height * 0.93).toBeCloseTo(210.2, 0);
  });

  it("sofa 50 cm dan kursi 95 cm terkalibrasi di 3×3×2.5 m", () => {
    const scale = visualPxPerCm(PHOTO_H, booth3x3x25);
    const sofa = trueNodeSize(SOFA, scale, { wRatio: 0.97, hRatio: 0.93 }, 1408 / 768);
    expect(sofa.height * 0.93).toBeCloseTo(50 * scale, 0);
    expect(sofa.height * 0.93).toBeCloseTo(65.7, 0);
    expect(sofa.width / sofa.height).toBeCloseTo(1408 / 768, 4);
    const chair = trueNodeSize(CHAIR, scale, { wRatio: 0.98, hRatio: 0.95 }, 1.0);
    expect(chair.height * 0.95).toBeCloseTo(95 * scale, 0);
    expect(chair.height * 0.95).toBeCloseTo(124.8, 0);
  });

  it("tanpa trim/aspek: fallback rasio spec dan clamp aman stage", () => {
    const scale = visualPxPerCm(PHOTO_H, booth3x3x25);
    const node = trueNodeSize(SIGNAGE, scale, null, null);
    expect(node.width / node.height).toBeCloseTo(55 / 160, 6);
    expect(node.width).toBeLessThanOrEqual(1024);
    expect(node.height).toBeLessThanOrEqual(768);
    const huge = trueNodeSize(
      { dim_length_cm: 3000, dim_width_cm: 100, dim_height_cm: 3000 },
      scale,
      null,
      1.0,
    );
    expect(huge.width).toBeLessThanOrEqual(1024);
    expect(huge.height).toBeLessThanOrEqual(768);
    expect(huge.width / huge.height).toBeCloseTo(1.0, 6);
  });

  it("faktor perspektif lantai: 0.90 belakang → 1.08 depan, clamp di luar", () => {
    const box = { x: 82, y: 20, width: 860, height: 728 };
    expect(perspectiveFactorAtY(20, box)).toBeCloseTo(0.9, 9);
    expect(perspectiveFactorAtY(20 + 728, box)).toBeCloseTo(1.08, 9);
    expect(perspectiveFactorAtY(20 + 364, box)).toBeCloseTo(0.99, 9);
    expect(perspectiveFactorAtY(-500, box)).toBeCloseTo(0.9, 9);
    expect(perspectiveFactorAtY(5000, box)).toBeCloseTo(1.08, 9);
  });

  it("jepit pita skala 85%–115% seragam + snap-back", () => {
    const inside = clampToScaleBand(226, 226, 226, 226);
    expect(inside).toEqual({ width: 226, height: 226, scale: 1, clamped: false });
    const small = clampToScaleBand(100, 100, 226, 226);
    expect(small.scale).toBeCloseTo(0.85, 9);
    expect(small.width).toBeCloseTo(226 * 0.85, 6);
    expect(small.height).toBeCloseTo(226 * 0.85, 6);
    expect(small.clamped).toBe(true);
    const big = clampToScaleBand(400, 400, 226, 226);
    expect(big.scale).toBeCloseTo(1.15, 9);
    expect(big.clamped).toBe(true);
    // Reset Skala Asli = tepat 100% ukuran sejati.
    const reset = clampToScaleBand(226, 226, 226, 226);
    expect(reset.scale).toBe(1);
    expect(reset.clamped).toBe(false);
  });

  it("alphaTrimBox mengukur bbox alfa terlihat", () => {
    // Kanvas 4×4: hanya kolom x=1..2, baris y=0..3 terisi (alfa 255).
    const data = new Array(4 * 4 * 4).fill(0);
    for (let y = 0; y < 4; y++) {
      for (const x of [1, 2]) {
        data[(y * 4 + x) * 4 + 3] = 255;
      }
    }
    expect(alphaTrimBox(data, 4, 4)).toEqual({ wRatio: 0.5, hRatio: 1 });
    expect(alphaTrimBox(new Array(4 * 4 * 4).fill(0), 4, 4)).toBeNull();
    expect(alphaTrimBox([], 0, 0)).toBeNull();
    expect(alphaTrimBox([1, 2, 3], 4, 4)).toBeNull();
  });
});
