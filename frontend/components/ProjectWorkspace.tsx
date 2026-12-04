"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import AssetUploadForm from "@/components/AssetUploadForm";
import { apiDelete, ASSET_CATEGORIES, type Asset, type ProjectDetail } from "@/lib/api";

const BOOTH_LABEL: Record<string, string> = {
  inline: "Inline",
  corner: "Corner",
  peninsula: "Peninsula",
  island: "Island",
};

// Sisi yang terbuka per tipe bukaan (dipakai penanda denah).
const OPEN_SIDES: Record<string, string[]> = {
  inline: ["front"],
  corner: ["front", "right"],
  peninsula: ["front", "left", "right"],
  island: ["front", "back", "left", "right"],
};

export default function ProjectWorkspace({
  project,
  initialAssets,
}: {
  project: ProjectDetail;
  initialAssets: Asset[];
}) {
  const router = useRouter();
  const [assets, setAssets] = useState<Asset[]>(initialAssets);
  const [busyId, setBusyId] = useState<string | null>(null);

  const W = project.booth_width_cm;
  const L = project.booth_length_cm;
  const H = project.booth_height_cm;
  const areaM2 = ((W / 100) * (L / 100)).toFixed(1);
  const openSides = OPEN_SIDES[project.booth_type] ?? ["front"];

  async function removeAsset(id: string) {
    setBusyId(id);
    try {
      await apiDelete(`/assets/${id}`);
      setAssets((prev) => prev.filter((a) => a.id !== id));
    } finally {
      setBusyId(null);
    }
  }

  return (
    <main className="min-h-screen bg-slate-950 text-slate-100">
      <div className="mx-auto flex max-w-6xl flex-col gap-8 px-6 py-10">
        <header className="flex flex-col gap-3">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <h1 className="text-3xl font-semibold tracking-tight">{project.title}</h1>
              <p className="mt-1 font-mono text-xs text-slate-500">
                {W} × {L} × {H} cm · {areaM2} m² · {BOOTH_LABEL[project.booth_type] ?? project.booth_type} ·{" "}
                {project.lighting_preset}
              </p>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/40 px-4 py-2 font-mono text-[11px] text-slate-400">
              aset: {assets.length} · penempatan: {project.placement_count}
            </div>
          </div>
        </header>

        <div className="grid gap-6 lg:grid-cols-[1.15fr_1fr]">
          <section className="flex flex-col gap-4 rounded-2xl border border-slate-800 bg-slate-900/30 p-6">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-medium uppercase tracking-wider text-slate-400">
                Denah skala — {W} × {L} cm
              </h2>
              <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] uppercase tracking-wider text-slate-400">
                preview
              </span>
            </div>

            <div className="flex justify-center">
              <div
                className="relative overflow-hidden rounded-lg border border-slate-700 bg-[linear-gradient(0deg,rgba(148,163,184,0.08)_1px,transparent_1px),linear-gradient(90deg,rgba(148,163,184,0.08)_1px,transparent_1px)] bg-[length:24px_24px]"
                style={{
                  aspectRatio: `${W} / ${L}`,
                  height: L >= W ? "440px" : "auto",
                  width: L >= W ? "auto" : "100%",
                  maxWidth: "100%",
                }}
              >
                {/* sisi bukaan: garis tebal aksen; sisi tertutup: garis solid gelap */}
                <div className="pointer-events-none absolute inset-0">
                  <span
                    className={`absolute inset-x-0 ${openSides.includes("front") ? "bottom-0 h-[3px] bg-sky-400" : "bottom-0 h-[3px] bg-slate-700"}`}
                  />
                  <span
                    className={`absolute inset-x-0 ${openSides.includes("back") ? "top-0 h-[3px] bg-sky-400" : "top-0 h-[3px] bg-slate-700"}`}
                  />
                  <span
                    className={`absolute inset-y-0 ${openSides.includes("left") ? "left-0 w-[3px] bg-sky-400" : "left-0 w-[3px] bg-slate-700"}`}
                  />
                  <span
                    className={`absolute inset-y-0 ${openSides.includes("right") ? "right-0 w-[3px] bg-sky-400" : "right-0 w-[3px] bg-slate-700"}`}
                  />
                </div>

                <span className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 whitespace-nowrap rounded bg-slate-950/70 px-2 py-0.5 font-mono text-[10px] uppercase tracking-widest text-slate-400">
                  area booth · {areaM2} m²
                </span>
                <span className="absolute bottom-2 right-3 rounded bg-slate-950/80 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                  {W / 100} m
                </span>
                <span className="absolute left-3 top-2 rounded bg-slate-950/80 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                  {L / 100} m
                </span>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[10px] uppercase tracking-wider text-slate-400">
              <span className="flex items-center gap-1.5">
                <span className="h-[3px] w-5 bg-sky-400" /> sisi bukaan
              </span>
              <span className="flex items-center gap-1.5">
                <span className="h-[3px] w-5 bg-slate-700" /> dinding tertutup
              </span>
              <span className="ml-auto font-mono normal-case tracking-normal text-slate-600">
                tinggi dinding {H / 100} m
              </span>
            </div>

            <p className="text-xs leading-relaxed text-slate-400">
              Kanvas editor presisi (drag-drop, micro-nudge 1/2/10 px, layer, lock position)
              menyusul di Fase 1.4 sesuai spesifikasi kanvas.
            </p>
          </section>

          <section className="flex flex-col gap-5 rounded-2xl border border-slate-800 bg-slate-900/30 p-6">
            <h2 className="text-sm font-medium uppercase tracking-wider text-slate-400">
              Upload aset item
            </h2>
            <AssetUploadForm
              onUploaded={(asset) => {
                setAssets((prev) => [asset, ...prev]);
                router.refresh();
              }}
            />
          </section>
        </div>

        <section className="flex flex-col gap-4">
          <h2 className="text-sm font-medium uppercase tracking-wider text-slate-400">
            Aset ({assets.length})
          </h2>
          {assets.length === 0 ? (
            <p className="rounded-xl border border-dashed border-slate-800 px-4 py-10 text-center text-xs text-slate-600">
              Belum ada aset. Upload foto barang beserta dimensi fisiknya di panel kanan.
            </p>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {assets.map((asset) => {
                const footprint = asset.dim_width_cm * asset.dim_length_cm;
                const share = (footprint / (W * L)) * 100;
                const label =
                  ASSET_CATEGORIES.find((c) => c.value === asset.category)?.label ?? asset.category;
                return (
                  <article
                    key={asset.id}
                    className="flex gap-4 rounded-xl border border-slate-800 bg-slate-900/40 p-3"
                  >
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={asset.nobg_png_url ?? asset.original_url}
                      alt={asset.name}
                      className="h-20 w-20 shrink-0 rounded-lg border border-slate-800 bg-slate-950 object-contain"
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-start justify-between gap-2">
                        <h3 className="truncate text-sm font-medium text-slate-100">{asset.name}</h3>
                        <button
                          onClick={() => void removeAsset(asset.id)}
                          disabled={busyId === asset.id}
                          className="shrink-0 text-[10px] uppercase tracking-wider text-slate-600 transition hover:text-red-400 disabled:opacity-40"
                        >
                          hapus
                        </button>
                      </div>
                      <p className="mt-0.5 text-[11px] text-slate-400">{label}</p>
                      <p className="mt-1 font-mono text-[11px] text-slate-400">
                        {asset.dim_length_cm} × {asset.dim_width_cm} × {asset.dim_height_cm} cm
                      </p>
                      <p className="font-mono text-[11px] text-slate-400">
                        {share.toFixed(1)}% luas lantai · Rp{" "}
                        {asset.estimated_unit_price.toLocaleString("id-ID")}
                      </p>
                      <p className="mt-1 font-mono text-[10px] uppercase tracking-wider text-slate-400">
                        {asset.nobg_png_url ? "background dihapus" : "background asli"}
                      </p>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </main>
  );
}
