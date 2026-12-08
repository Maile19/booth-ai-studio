import { describe, expect, it } from "vitest";

import {
  VIEW_IDS,
  blankViewsState,
  buildCanvasStateJson,
  coerceSpatialMap,
  coerceViewsState,
  depthLengthRatio,
  getMasterView,
  isViewId,
  orderedRenderedViews,
  parseCanvasStateBlob,
  projectPlacement,
  projectSpatial,
  projectedSize,
  spatialFromMasterPlacement,
  spatialFromViewGeom,
  stageBoxFor,
  unprojectToSpatial,
  type SpatialPos,
  type StageBox,
} from "./viewport-projection";

const BOOTH = {
  booth_width_cm: 300,
  booth_length_cm: 300,
  booth_height_cm: 250,
  booth_type: "inline",
};

const box: StageBox = stageBoxFor(BOOTH);
const EPS = 1e-9;
const close = (a: number, b: number) => expect(Math.abs(a - b)).toBeLessThan(1e-6);

function expectSpatialClose(a: SpatialPos, b: SpatialPos) {
  close(a.x, b.x);
  close(a.y, b.y);
  close(a.z, b.z);
}

describe("isViewId / VIEW_IDS", () => {
  it("mengenali 4 id view dan menolak lainnya", () => {
    expect(VIEW_IDS).toEqual(["front", "angle", "side", "top"]);
    for (const id of VIEW_IDS) expect(isViewId(id)).toBe(true);
    expect(isViewId("orbit")).toBe(false);
    expect(isViewId(null)).toBe(false);
  });
});

describe("project/unproject round-trip per view", () => {
  const samples: SpatialPos[] = [
    { x: 0.1, y: 0, z: 0.9 },
    { x: 0.5, y: 0.25, z: 0.5 },
    { x: 0.83, y: 0.6, z: 0.12 },
    { x: 0, y: 1, z: 1 },
    { x: 1, y: 0, z: 0 },
  ];
  it.each([["front"], ["side"], ["top"]] as const)(
    "round-trip %s stabil pada sumbu terlihat",
    (view) => {
      for (const s of samples) {
        const pt = projectSpatial(s, view, box);
        const back = unprojectToSpatial(pt, view, box, s);
        expectSpatialClose(back, s);
      }
    },
  );

  it("round-trip angle stabil dengan elevasi dipertahankan", () => {
    for (const s of samples) {
      const pt = projectSpatial(s, "angle", box);
      const back = unprojectToSpatial(pt, "angle", box, s);
      expectSpatialClose(back, s);
      // Proyeksi ulang identik (titik tetap).
      const pt2 = projectSpatial(back, "angle", box);
      close(pt2.cx, pt.cx);
      close(pt2.bottom, pt.bottom);
    }
  });

  it("unproject angle mempertahankan y saat ini bila elevasi tak diketahui", () => {
    const held: SpatialPos = { x: 0.5, y: 0.3, z: 0.5 };
    const out = unprojectToSpatial({ cx: box.x, bottom: box.y }, "angle", box, held);
    expect(out.y).toBeCloseTo(0.3, 9);
    expect(out.x).toBeGreaterThanOrEqual(0);
    expect(out.z).toBeLessThanOrEqual(1);
  });
});

describe("sinkronisasi lintas view (front <-> angle <-> side <-> top)", () => {
  it("edit di front (x,y) terlihat konsisten di semua view", () => {
    const before: SpatialPos = { x: 0.2, y: 0.1, z: 0.7 };
    const dragPt = projectSpatial({ x: 0.65, y: 0.4, z: 0.7 }, "front", box);
    const after = unprojectToSpatial(dragPt, "front", box, before);
    expect(after.z).toBeCloseTo(0.7, 9); // z dipertahankan
    // Sumbu bersama antar view identik.
    const pFront = projectSpatial(after, "front", box);
    const pTop = projectSpatial(after, "top", box);
    close(pFront.cx, pTop.cx); // x bersama front<->top
    const pSide = projectSpatial(after, "side", box);
    close(pFront.bottom, pSide.bottom); // elevasi bersama front<->side
  });

  it("edit di top (x,z) mempertahankan elevasi dan konsisten di front/side", () => {
    const before: SpatialPos = { x: 0.2, y: 0.35, z: 0.7 };
    const planPt = projectSpatial({ x: 0.7, y: 0.35, z: 0.25 }, "top", box);
    const after = unprojectToSpatial(planPt, "top", box, before);
    expect(after.y).toBeCloseTo(0.35, 9);
    close(after.x, 0.7);
    close(after.z, 0.25);
    // Kedalaman baru terbaca di side (horizontal) dan angle.
    close(projectSpatial(after, "side", box).cx, box.x + 0.25 * box.width);
  });

  it("edit di side (z,y) mempertahankan x", () => {
    const before: SpatialPos = { x: 0.4, y: 0, z: 0.5 };
    const pt = projectSpatial({ x: 0.4, y: 0.2, z: 0.9 }, "side", box);
    const after = unprojectToSpatial(pt, "side", box, before);
    expect(after.x).toBeCloseTo(0.4, 9);
    close(after.z, 0.9);
    close(after.y, 0.2);
  });

  it("drag vertikal di angle menggerakkan kedalaman, bukan elevasi", () => {
    const before: SpatialPos = { x: 0.5, y: 0.1, z: 0.5 };
    const p0 = projectSpatial(before, "angle", box);
    // Seret ke atas layar (= menjauhi kamera).
    const after = unprojectToSpatial(
      { cx: p0.cx, bottom: p0.bottom - box.height * 0.1 },
      "angle",
      box,
      before,
    );
    expect(after.y).toBeCloseTo(0.1, 9);
    expect(after.z).toBeLessThan(0.5);
  });
});

describe("projectPlacement / spatialFromViewGeom", () => {
  const geom = { pos_x_px: 200, pos_y_px: 300, width_px: 120, height_px: 180 };

  it("front: posisi jangkar bawah-tengah dan ukuran master utuh", () => {
    const out = projectPlacement(geom, { x: 0.5, y: 0, z: 0.5 }, "front", box);
    expect(out.width_px).toBe(120);
    expect(out.height_px).toBe(180);
    close(out.pos_x_px + 60, box.x + box.width / 2);
    close(out.pos_y_px + 180, box.y + box.height);
  });

  it("side: lebar diskalakan rasio kedalaman/panjang", () => {
    const out = projectPlacement(geom, { x: 0.5, y: 0, z: 0.5 }, "side", box, 0.5);
    expect(out.width_px).toBe(60);
    expect(out.height_px).toBe(180);
  });

  it("top: footprint denah terpusat pada (x,z)", () => {
    const out = projectPlacement(geom, { x: 0.25, y: 0.9, z: 0.75 }, "top", box, 2);
    expect(out.width_px).toBe(120);
    expect(out.height_px).toBe(240);
    close(out.pos_x_px + 60, box.x + 0.25 * box.width);
    close(out.pos_y_px + 120, box.y + 0.75 * box.height);
  });

  it("spatialFromViewGeom membalik projectPlacement", () => {
    for (const view of VIEW_IDS) {
      const s: SpatialPos = { x: 0.3, y: view === "top" ? 0.4 : 0.2, z: 0.6 };
      const projected = projectPlacement(geom, s, view, box, 1.2);
      const back = spatialFromViewGeom(projected, view, box, s);
      expectSpatialClose(back, s);
    }
  });

  it("depthLengthRatio fallback aman", () => {
    expect(depthLengthRatio({ dim_length_cm: 100, dim_width_cm: 50 })).toBe(0.5);
    expect(depthLengthRatio({ dim_length_cm: 0, dim_width_cm: 50 })).toBe(1);
    expect(depthLengthRatio(null)).toBe(1);
    expect(depthLengthRatio(undefined)).toBe(1);
  });

  it("clamp pada titik di luar box dan box degenerat", () => {
    const out = unprojectToSpatial({ cx: -5000, bottom: 99999 }, "front", box, {
      x: 0.5, y: 0.5, z: 0.5,
    });
    expect(out).toEqual({ x: 0, y: 0, z: 0.5 });
    const held: SpatialPos = { x: 0.2, y: 0.3, z: 0.4 };
    expect(
      unprojectToSpatial({ cx: 0, bottom: 0 }, "front", { ...box, width: 0 }, held),
    ).toEqual(held);
  });
});

describe("inisialisasi legacy dari placement master 2D", () => {
  it("master front: x,y dari posisi; z default 0.5", () => {
    const geom = {
      pos_x_px: box.x + box.width * 0.5 - 50,
      pos_y_px: box.y + box.height - 100,
      width_px: 100,
      height_px: 100,
    };
    const s = spatialFromMasterPlacement(geom, "front", box);
    close(s.x, 0.5);
    close(s.y, 0);
    expect(s.z).toBe(0.5);
  });

  it("master angle: deterministik dengan y elevasi penuh + z tengah", () => {
    const geom = { pos_x_px: 300, pos_y_px: 250, width_px: 100, height_px: 150 };
    const s = spatialFromMasterPlacement(geom, "angle", box);
    expect(s).toEqual(spatialFromMasterPlacement(geom, "angle", box));
    expect(s.z).toBe(0.5);
    close(s.y, (box.y + box.height - 400) / box.height);
    // Titik tetap: proyeksi -> unproject (y dipertahankan) stabil.
    const projected = projectPlacement(geom, s, "angle", box);
    const back = spatialFromViewGeom(projected, "angle", box, s);
    expectSpatialClose(back, s);
  });
});

describe("parse/build state blob (kompatibilitas mundur)", () => {
  it("blob null + base -> master front rendered (legacy)", () => {
    const { views, spatial } = parseCanvasStateBlob(null, "/media/old/base.png");
    expect(views.front).toMatchObject({
      status: "rendered", base_image_url: "/media/old/base.png", is_master: true,
    });
    expect(views.side.status).toBe("ready");
    expect(spatial).toEqual({});
  });

  it("blob rusak + tanpa base -> semua ready", () => {
    const { views } = parseCanvasStateBlob("{{{rusak", null);
    for (const id of VIEW_IDS) expect(views[id].status).toBe("ready");
    expect(getMasterView(views)).toBeNull();
  });

  it("state existing dipertahankan + master ganda diperbaiki", () => {
    const raw = JSON.stringify({
      version: 1,
      views: {
        front: { status: "rendered", base_image_url: "/f.png", is_master: true },
        angle: { status: "rendered", base_image_url: "/a.png", is_master: true },
      },
      spatial_positions: {
        p1: { x: 0.1, y: 0.2, z: 0.3 },
        rusak: { x: "a" },
      },
    });
    const { views, spatial } = parseCanvasStateBlob(raw, "/media/old/base.png");
    expect(getMasterView(views)).toBe("front");
    expect(views.angle.is_master).toBe(false);
    expect(views.angle.base_image_url).toBe("/a.png");
    expect(spatial).toEqual({ p1: { x: 0.1, y: 0.2, z: 0.3 } });
  });

  it("buildCanvasStateJson menyertakan views + spatial", () => {
    const views = blankViewsState();
    views.front.status = "rendered";
    const json = buildCanvasStateJson([{ id: "p1" }], views, {
      p1: { x: 0, y: 0, z: 1 },
    });
    const decoded = JSON.parse(json);
    expect(decoded.version).toBe(1);
    expect(decoded.views.front.status).toBe("rendered");
    expect(decoded.spatial_positions).toEqual({ p1: { x: 0, y: 0, z: 1 } });
  });

  it("orderedRenderedViews: master dulu", () => {
    const views = blankViewsState();
    views.side = { ...views.side, status: "rendered", base_image_url: "/s.png" };
    views.top = {
      ...views.top, status: "rendered", base_image_url: "/t.png", is_master: true,
    };
    expect(orderedRenderedViews(views)).toEqual(["top", "side"]);
    expect(getMasterView(views)).toBe("top");
  });

  it("coerce menoleransi nilai aneh", () => {
    expect(coerceViewsState(null).front.status).toBe("ready");
    expect(coerceSpatialMap([])).toEqual({});
    expect(coerceSpatialMap(null)).toEqual({});
  });
});

describe("projectedSize", () => {
  it("front/angle memakai ukuran master; top memakai footprint", () => {
    expect(projectedSize(120, 180, "front", 0.5)).toEqual({ width: 120, height: 180 });
    expect(projectedSize(120, 180, "angle", 0.5)).toEqual({ width: 120, height: 180 });
    expect(projectedSize(120, 180, "side", 0.5)).toEqual({ width: 60, height: 180 });
    expect(projectedSize(120, 180, "top", 0.5)).toEqual({ width: 120, height: 60 });
    expect(projectedSize(2, 3, "top", 1).width).toBeGreaterThanOrEqual(8);
  });
});

describe("EPS sanity", () => {
  it("epsilon tiny", () => {
    expect(EPS).toBeLessThan(1e-8);
  });
});
