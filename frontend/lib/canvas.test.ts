import { describe, expect, it } from "vitest";

import { containRect, renormalizeZ, reorderLayer, sortByZ } from "./canvas";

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
