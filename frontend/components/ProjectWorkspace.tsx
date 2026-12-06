"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import AssetUploadForm from "@/components/AssetUploadForm";
import {
  apiDelete,
  apiGet,
  apiSend,
  PLACEMENT_ZONE_LABELS,
  type Asset,
  type AssetCategoryOption,
  type PlacementZone,
  type ProjectDetail,
} from "@/lib/api";

const BOOTH_LABEL: Record<string, string> = {
  inline: "Inline",
  corner: "Corner",
  peninsula: "Peninsula",
  island: "Island",
};

const OPEN_SIDES: Record<string, string[]> = {
  inline: ["front"],
  corner: ["front", "right"],
  peninsula: ["front", "left", "right"],
  island: ["front", "back", "left", "right"],
};

const ZONE_OPTIONS = Object.entries(PLACEMENT_ZONE_LABELS).map(([value, label]) => ({
  value,
  label,
}));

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

  const [categories, setCategories] = useState<AssetCategoryOption[]>([]);
  const [categoriesLoading, setCategoriesLoading] = useState(true);
  const [categoryFilter, setCategoryFilter] = useState<string>("all");

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editCategory, setEditCategory] = useState("");
  const [editZone, setEditZone] = useState("");
  const [editBusy, setEditBusy] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);

  const W = project.booth_width_cm;
  const L = project.booth_length_cm;
  const H = project.booth_height_cm;
  const areaM2 = ((W / 100) * (L / 100)).toFixed(1);
  const openSides = OPEN_SIDES[project.booth_type] ?? ["front"];

  useEffect(() => {
    let cancelled = false;
    apiGet<AssetCategoryOption[]>("/taxonomy/asset-categories")
      .then((data) => {
        if (!cancelled) setCategories(data);
      })
      .catch(() => {
        if (!cancelled) setCategories([]);
      })
      .finally(() => {
        if (!cancelled) setCategoriesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const categoryBySlug = useMemo(() => {
    const map: Record<string, AssetCategoryOption> = {};
    for (const category of categories) map[category.slug] = category;
    return map;
  }, [categories]);

  const filterOptions = useMemo(() => {
    const counts = new Map<string, number>();
    for (const asset of assets) {
      if (!asset.category_slug) continue;
      counts.set(asset.category_slug, (counts.get(asset.category_slug) ?? 0) + 1);
    }
    return Array.from(counts.entries())
      .map(([slug, count]) => ({
        slug,
        label: categoryBySlug[slug]?.name_id ?? slug,
        count,
      }))
      .sort((a, b) => a.label.localeCompare(b.label));
  }, [assets, categoryBySlug]);

  const visibleAssets =
    categoryFilter === "all"
      ? assets
      : assets.filter((asset) => asset.category_slug === categoryFilter);

  function categoryLabel(asset: Asset) {
    if (asset.category_slug && categoryBySlug[asset.category_slug]) {
      return categoryBySlug[asset.category_slug].name_id;
    }
    return asset.category_slug || asset.category || "Lainnya";
  }

  function zoneLabel(zone: string | null | undefined) {
    if (!zone) return "—";
    return PLACEMENT_ZONE_LABELS[zone as PlacementZone] ?? zone;
  }

  function startEdit(asset: Asset) {
    setEditingId(asset.id);
    setEditCategory(asset.category_slug ?? "");
    setEditZone(asset.placement_zone ?? "");
    setEditError(null);
  }

  function handleEditCategoryChange(slug: string) {
    setEditCategory(slug);
    const next = categories.find((category) => category.slug === slug);
    if (next) setEditZone(next.placement_zone);
  }

  async function saveEdit(asset: Asset) {
    if (!editCategory || !editZone) {
      setEditError("Pilih kategori dan zona penempatan.");
      return;
    }
    setEditBusy(true);
    setEditError(null);
    try {
      const updated = await apiSend<Asset>("PATCH", `/assets/${asset.id}`, {
        category_slug: editCategory,
        placement_zone: editZone,
      });
      if (updated) {
        setAssets((prev) => prev.map((item) => (item.id === asset.id ? updated : item)));
      }
      setEditingId(null);
    } catch (err) {
      setEditError(err instanceof Error ? err.message : "Gagal menyimpan edit");
    } finally {
      setEditBusy(false);
    }
  }

  async function removeAsset(id: string) {
    setBusyId(id);
    try {
      await apiDelete(`/assets/${id}`);
      setAssets((prev) => prev.filter((asset) => asset.id !== id));
      if (editingId === id) setEditingId(null);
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
              <a href="/guide.html" target="_blank" className="mt-1 block text-xs text-cyan-400 hover:text-cyan-300">
                Panduan Pengguna ↗
              </a>
              <p className="mt-1 font-mono text-xs text-slate-500">
                {W} × {L} × {H} cm · {areaM2} m² · tinggi {H / 100} m ·{" "}
                {BOOTH_LABEL[project.booth_type] ?? project.booth_type} (bukaan: {openSides.join(", ")}) ·{" "}
                {project.lighting_preset}
              </p>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/40 px-4 py-2 font-mono text-[11px] text-slate-400">
              aset: {assets.length} · penempatan: {project.placement_count}
            </div>
          </div>
        </header>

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

        <section className="flex flex-col gap-4">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <h2 className="text-sm font-medium uppercase tracking-wider text-slate-400">
              Aset ({visibleAssets.length}
              {categoryFilter !== "all" ? `/${assets.length}` : ""})
            </h2>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => setCategoryFilter("all")}
                className={`rounded-full px-3 py-1 text-[11px] font-semibold transition ${
                  categoryFilter === "all"
                    ? "bg-gradient-to-r from-cyan-400/20 via-sky-500/20 to-fuchsia-400/20 text-white ring-1 ring-inset ring-cyan-300/60 shadow-[0_0_20px_rgba(0,240,255,0.18)]"
                    : "border border-white/10 bg-white/[0.03] text-slate-400 hover:border-cyan-300/30 hover:text-slate-200"
                }`}
              >
                Semua
                <span className="ml-1.5 font-mono text-[10px] opacity-70">({assets.length})</span>
              </button>
              {filterOptions.map((option) => (
                <button
                  key={option.slug}
                  type="button"
                  onClick={() => setCategoryFilter(option.slug)}
                  className={`rounded-full px-3 py-1 text-[11px] font-semibold transition ${
                    categoryFilter === option.slug
                      ? "bg-gradient-to-r from-cyan-400/20 via-sky-500/20 to-fuchsia-400/20 text-white ring-1 ring-inset ring-cyan-300/60 shadow-[0_0_20px_rgba(0,240,255,0.18)]"
                      : "border border-white/10 bg-white/[0.03] text-slate-400 hover:border-cyan-300/30 hover:text-slate-200"
                  }`}
                  title={`${option.count} aset`}
                >
                  {option.label}
                  <span className="ml-1.5 font-mono text-[10px] opacity-70">({option.count})</span>
                </button>
              ))}
            </div>
          </div>

          {assets.length === 0 ? (
            <p className="rounded-xl border border-dashed border-slate-800 px-4 py-10 text-center text-xs text-slate-600">
              Belum ada aset. Upload foto barang beserta dimensi fisiknya di panel kanan.
            </p>
          ) : visibleAssets.length === 0 ? (
            <p className="rounded-xl border border-dashed border-slate-800 px-4 py-10 text-center text-xs text-slate-600">
              Tidak ada aset di kategori ini. Pilih “Semua” untuk melihat seluruh aset.
            </p>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {visibleAssets.map((asset) => {
                const footprint = asset.dim_width_cm * asset.dim_length_cm;
                const share = (footprint / (W * L)) * 100;
                return (
                  <article
                    key={asset.id}
                    className="flex flex-col gap-3 rounded-2xl border border-white/10 bg-slate-900/40 p-3 transition hover:border-white/20"
                  >
                    <div className="flex gap-3">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={asset.nobg_png_url ?? asset.original_url}
                        alt={asset.name}
                        className="h-20 w-20 shrink-0 rounded-xl border border-slate-800 bg-slate-950 object-contain"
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
                        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                          <span className="rounded-md bg-gradient-to-r from-cyan-400/15 to-fuchsia-400/15 px-2 py-0.5 text-[10px] font-semibold text-cyan-100 ring-1 ring-inset ring-cyan-300/25">
                            {categoryLabel(asset)} · {zoneLabel(asset.placement_zone)}
                          </span>
                          {asset.auto_classified && (
                            <span className="rounded-full border border-white/10 bg-white/5 px-2 py-0.5 text-[10px] text-slate-400">
                              AI
                            </span>
                          )}
                        </div>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/5 pt-2">
                      <p className="font-mono text-[11px] text-slate-400">
                        {asset.dim_length_cm} × {asset.dim_width_cm} × {asset.dim_height_cm} cm ·{" "}
                        {share.toFixed(1)}% luas lantai · Rp{" "}
                        {asset.estimated_unit_price.toLocaleString("id-ID")}
                      </p>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => startEdit(asset)}
                          disabled={editingId === asset.id}
                          className="rounded-full border border-white/10 px-2.5 py-1 text-[10px] font-semibold text-slate-300 transition hover:border-cyan-300/40 hover:text-cyan-100 disabled:opacity-40"
                        >
                          {editingId === asset.id ? "Mengedit…" : "Edit"}
                        </button>
                        <span className="font-mono text-[10px] uppercase tracking-wider text-slate-500">
                          {asset.nobg_png_url ? "bg dihapus" : "bg asli"}
                        </span>
                      </div>
                    </div>

                    {editingId === asset.id && (
                      <div className="rounded-xl border border-white/10 bg-[#05050A]/60 p-3">
                        <div className="grid gap-2 sm:grid-cols-2">
                          <label className="flex flex-col gap-1">
                            <span className="text-[10px] uppercase tracking-wider text-slate-500">
                              Kategori
                            </span>
                            <select
                              value={editCategory}
                              onChange={(event) => handleEditCategoryChange(event.target.value)}
                              className="w-full truncate rounded-lg border border-white/10 bg-[#0B0E18] px-2 py-1.5 text-[11px] text-slate-200 outline-none transition focus:border-cyan-300/60"
                            >
                              <option value="">Pilih kategori</option>
                              {categories.map((category) => (
                                <option key={category.slug} value={category.slug}>
                                  {category.name_id}
                                </option>
                              ))}
                            </select>
                          </label>
                          <label className="flex flex-col gap-1">
                            <span className="text-[10px] uppercase tracking-wider text-slate-500">
                              Zona Penempatan
                            </span>
                            <select
                              value={editZone}
                              onChange={(event) => setEditZone(event.target.value)}
                              className="w-full truncate rounded-lg border border-white/10 bg-[#0B0E18] px-2 py-1.5 text-[11px] text-slate-200 outline-none transition focus:border-cyan-300/60"
                            >
                              <option value="">Pilih zona</option>
                              {ZONE_OPTIONS.map((zone) => (
                                <option key={zone.value} value={zone.value}>
                                  {zone.label}
                                </option>
                              ))}
                            </select>
                          </label>
                        </div>
                        {editError && (
                          <p className="mt-2 text-[10px] text-red-300">{editError}</p>
                        )}
                        <div className="mt-2 flex justify-end gap-2">
                          <button
                            type="button"
                            onClick={() => setEditingId(null)}
                            disabled={editBusy}
                            className="rounded-full border border-white/10 px-2.5 py-1 text-[10px] font-semibold text-slate-300 transition hover:bg-white/5 disabled:opacity-40"
                          >
                            Batal
                          </button>
                          <button
                            type="button"
                            onClick={() => void saveEdit(asset)}
                            disabled={editBusy}
                            className="rounded-full bg-gradient-to-r from-cyan-400/30 to-fuchsia-400/30 px-2.5 py-1 text-[10px] font-semibold text-white ring-1 ring-inset ring-cyan-300/40 transition hover:from-cyan-400/40 hover:to-fuchsia-400/40 disabled:opacity-40"
                          >
                            {editBusy ? "Menyimpan…" : "Simpan"}
                          </button>
                        </div>
                      </div>
                    )}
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