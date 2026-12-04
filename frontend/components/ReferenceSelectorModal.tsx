/* eslint-disable */
"use client";

import { useCallback, useEffect, useState } from "react";
import { apiGet, apiPostJson, type ProjectDetail } from "@/lib/api";

export type ReferenceItem = {
  id: string;
  source_url: string;
  image_url: string;
  thumbnail_url: string;
  category_slug: string;
  style_tags: string[];
  color_palette: string[];
  resolution: string;
  caption_text: string;
  status: string;
};

type Props = {
  projectId: string;
  isOpen: boolean;
  onClose: () => void;
  onApplied: (referenceImageUrl: string) => void;
};

const CATEGORY_TABS = [
  { value: "", label: "Semua Kategori (60)" },
  { value: "tech-minimalist", label: "Tech Minimalist" },
  { value: "fnb-industrial", label: "F&B Industrial" },
  { value: "luxury-cosmetic", label: "Luxury Cosmetic" },
  { value: "automotive", label: "Automotive" },
];

export function ReferenceSelectorModal({ projectId, isOpen, onClose, onApplied }: Props) {
  const [items, setItems] = useState<ReferenceItem[]>([]);
  const [category, setCategory] = useState("");
  const [q, setQ] = useState("");
  const [loading, setLoading] = useState(false);
  const [applyingId, setApplyingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadReferences = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({ limit: "60" });
      if (category) params.append("category_slug", category);
      if (q) params.append("q", q);

      const res = await apiGet<{ items: ReferenceItem[] }>(`/references?${params.toString()}`);
      setItems(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Gagal memuat referensi");
    } finally {
      setLoading(false);
    }
  }, [category, q]);

  useEffect(() => {
    if (isOpen) {
      loadReferences();
    }
  }, [isOpen, loadReferences]);

  async function handleApply(ref: ReferenceItem) {
    setApplyingId(ref.id);
    setError(null);
    try {
      const updated = await apiPostJson<ProjectDetail>(`/projects/${projectId}/apply-reference`, {
        reference_id: ref.id,
      });
      if (updated.reference_image_url) {
        onApplied(updated.reference_image_url);
      }
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Gagal menerapkan referensi");
    } finally {
      setApplyingId(null);
    }
  }

  if (!isOpen) return null;

  const filteredItems = items.filter(
    (item) =>
      !q ||
      item.caption_text.toLowerCase().includes(q.toLowerCase()) ||
      item.style_tags.some((t) => t.toLowerCase().includes(q.toLowerCase())),
  );

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
      <div className="flex max-h-[90vh] w-full max-w-4xl flex-col rounded-2xl border border-slate-800 bg-slate-900 p-5 shadow-2xl text-slate-100">
        <div className="flex items-center justify-between border-b border-slate-800 pb-3">
          <div>
            <h3 className="text-base font-bold text-sky-400">Pilih Referensi Stand Booth</h3>
            <p className="text-xs text-slate-400">Pilih 1 dari 60 referensi kurasi untuk dijadikan Base Kanvas</p>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg border border-slate-700 px-3 py-1 text-xs text-slate-300 hover:bg-slate-800"
          >
            ✕ Tutup
          </button>
        </div>

        {error && <div className="mt-3 rounded-lg border border-red-500/30 bg-red-950/40 p-2 text-xs text-red-300">{error}</div>}

        {/* Filter Controls */}
        <div className="mt-4 flex flex-wrap items-center gap-2">
          {CATEGORY_TABS.map((tab) => (
            <button
              key={tab.value}
              onClick={() => setCategory(tab.value)}
              className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                category === tab.value
                  ? "bg-sky-500 text-white shadow-md"
                  : "border border-slate-700 bg-slate-950 text-slate-300 hover:bg-slate-800"
              }`}
            >
              {tab.label}
            </button>
          ))}
          <input
            type="text"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Cari gaya..."
            className="ml-auto rounded-xl border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-sky-500 focus:outline-none"
          />
        </div>

        {/* Reference Grid */}
        <div className="mt-4 overflow-y-auto grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-3 pr-1">
          {loading ? (
            <div className="col-span-full py-12 text-center text-xs text-slate-500">Memuat 60 referensi...</div>
          ) : filteredItems.length === 0 ? (
            <div className="col-span-full py-12 text-center text-xs text-slate-500">Tidak ada referensi ditemukan</div>
          ) : (
            filteredItems.map((ref) => (
              <div
                key={ref.id}
                className="flex flex-col justify-between rounded-xl border border-slate-800 bg-slate-950/70 p-2.5 transition hover:border-sky-500/50 hover:bg-slate-900"
              >
                <div>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={ref.thumbnail_url}
                    alt={ref.caption_text}
                    className="w-full h-24 object-cover rounded-lg border border-slate-800"
                  />
                  <div className="mt-2">
                    <span className="inline-block rounded bg-sky-500/10 px-1.5 py-0.5 text-[10px] font-bold text-sky-400 border border-sky-500/20">
                      {ref.category_slug}
                    </span>
                    <p className="mt-1 text-[11px] font-semibold text-slate-200 line-clamp-2">{ref.caption_text}</p>
                  </div>
                </div>

                <button
                  type="button"
                  onClick={() => handleApply(ref)}
                  disabled={applyingId === ref.id}
                  className="mt-3 w-full rounded-lg bg-sky-600 px-2 py-1.5 text-xs font-bold text-white hover:bg-sky-500 disabled:opacity-50 transition"
                >
                  {applyingId === ref.id ? "⏳ Menerapkan..." : "🎯 Gunakan sbg Base Kanvas"}
                </button>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
