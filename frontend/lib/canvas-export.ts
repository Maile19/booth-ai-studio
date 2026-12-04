/** Ekspor 3 peta kanvas untuk pipeline AI (Tahap 4).
 *
 * Semua berjalan di browser pada resolusi virtual 1024x768 — tidak ada render di server.
 */
import {
  STAGE_H,
  STAGE_W,
  boothRect,
  type BoothDims,
  type PlacementLike,
  sortByZ,
} from "@/lib/canvas";

export type ExportMaps = {
  composite: string;
  mask: string;
  layout: string;
};

function blank(): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.width = STAGE_W;
  canvas.height = STAGE_H;
  return canvas;
}

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`gagal memuat ${src}`));
    img.src = src;
  });
}

/** tempel dua layer PNG (background + aset) menjadi satu komposit. */
export async function composeLayers(bgDataUrl: string, assetsDataUrl: string): Promise<string> {
  const [bg, assets] = await Promise.all([loadImage(bgDataUrl), loadImage(assetsDataUrl)]);
  const canvas = blank();
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("canvas 2d tidak tersedia");
  ctx.drawImage(bg, 0, 0, STAGE_W, STAGE_H);
  ctx.drawImage(assets, 0, 0, STAGE_W, STAGE_H);
  return canvas.toDataURL("image/png");
}

/** Masker proteksi: latar hitam, siluet aset putih murni mengikuti kontur alpha PNG. */
export async function buildProtectionMask(
  placements: PlacementLike[],
  imageUrlByAsset: Record<string, string>,
): Promise<string> {
  const canvas = blank();
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("canvas 2d tidak tersedia");

  ctx.fillStyle = "#000000";
  ctx.fillRect(0, 0, STAGE_W, STAGE_H);

  for (const p of sortByZ(placements)) {
    const url = imageUrlByAsset[p.asset_id];
    if (!url) continue;

    let img: HTMLImageElement;
    try {
      img = await loadImage(url);
    } catch {
      // Aset gagal dimuat: gambar kotak putih agar area tetap terlindungi.
      ctx.fillStyle = "#FFFFFF";
      ctx.fillRect(p.pos_x_px, p.pos_y_px, p.width_px, p.height_px);
      continue;
    }

    const feathers = Math.max(2, Math.round(Math.min(p.width_px, p.height_px) * 0.02));
    const tile = document.createElement("canvas");
    tile.width = Math.max(1, Math.round(p.width_px));
    tile.height = Math.max(1, Math.round(p.height_px));
    const tctx = tile.getContext("2d");
    if (!tctx) continue;
    tctx.drawImage(img, 0, 0, tile.width, tile.height);
    // source-in: pertahankan alpha gambar, isi warnanya putih pekat.
    tctx.globalCompositeOperation = "source-in";
    tctx.fillStyle = "#FFFFFF";
    tctx.fillRect(0, 0, tile.width, tile.height);

    ctx.save();
    ctx.translate(p.pos_x_px + p.width_px / 2, p.pos_y_px + p.height_px / 2);
    ctx.rotate((p.rotation_deg * Math.PI) / 180);
    ctx.scale(p.flip_x ? -1 : 1, 1);
    ctx.shadowColor = "#FFFFFF";
    ctx.shadowBlur = feathers;
    ctx.drawImage(tile, -p.width_px / 2, -p.height_px / 2, p.width_px, p.height_px);
    ctx.restore();
  }

  return canvas.toDataURL("image/png");
}

/** Panduan tata letak untuk ControlNet: latar gelap, batas booth, bbox per item. */
export function buildLayoutGuide(placements: PlacementLike[], booth: BoothDims): string {
  const canvas = blank();
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("canvas 2d tidak tersedia");

  ctx.fillStyle = "#2b2b2b";
  ctx.fillRect(0, 0, STAGE_W, STAGE_H);

  const box = boothRect(booth);
  ctx.strokeStyle = "#8fd3ff";
  ctx.lineWidth = 3;
  ctx.strokeRect(box.x, box.y, box.width, box.height);

  const ordered = sortByZ(placements);
  ordered.forEach((p, index) => {
    const t = ordered.length > 1 ? index / (ordered.length - 1) : 1;
    const shade = Math.round(90 + t * 140); // makin dekat kamera makin terang
    ctx.fillStyle = `rgba(${shade}, ${shade}, ${shade}, 0.85)`;
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 1.5;
    ctx.save();
    ctx.translate(p.pos_x_px + p.width_px / 2, p.pos_y_px + p.height_px / 2);
    ctx.rotate((p.rotation_deg * Math.PI) / 180);
    ctx.fillRect(-p.width_px / 2, -p.height_px / 2, p.width_px, p.height_px);
    ctx.strokeRect(-p.width_px / 2, -p.height_px / 2, p.width_px, p.height_px);
    ctx.restore();

    ctx.fillStyle = "#0b0b0b";
    ctx.font = "12px monospace";
    ctx.fillText(String(p.z_index), p.pos_x_px + 4, p.pos_y_px + 14);
  });

  // skala referensi
  ctx.fillStyle = "#9ca3af";
  ctx.font = "13px monospace";
  ctx.fillText(`booth ${booth.booth_width_cm} x ${booth.booth_length_cm} cm`, box.x + 6, box.y - 10);
  return canvas.toDataURL("image/png");
}

export function dataUrlToBlob(dataUrl: string): Blob {
  const [head, body] = dataUrl.split(",");
  const mime = /:(.*?);/.exec(head)?.[1] ?? "image/png";
  const bin = atob(body);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], { type: mime });
}

export function downloadDataUrl(dataUrl: string, filename: string): void {
  const link = document.createElement("a");
  link.href = dataUrl;
  link.download = filename;
  link.click();
}

/** Unduh dari URL http(s)/storage (bukan data:) lewat fetch → Blob → anchor. */
export async function downloadUrl(url: string, filename: string): Promise<void> {
  if (url.startsWith("data:")) {
    downloadDataUrl(url, filename);
    return;
  }
  const token =
    typeof window !== "undefined" ? localStorage.getItem("token") : null;
  const res = await fetch(url, {
    cache: "no-store",
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
  });
  if (!res.ok) throw new Error(`Gagal mengunduh file (HTTP ${res.status})`);
  const blob = await res.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}
