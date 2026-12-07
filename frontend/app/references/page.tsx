"use client";

import { useEffect, useState } from "react";
import { ReferenceFiltersUI } from "@/components/ReferenceFilters";
import { RefFeed } from "@/components/ReferenceFilters";
import { apiGet } from "@/lib/api";

export default function ReferencesPage() {
  const [filters] = useState<{
    category_slug: string;
    style_tag: string | null;
    q: string;
    page: number;
    limit: number;
  }>({ category_slug: "", style_tag: null, q: "", page: 1, limit: 60 });
  const [data, setData] = useState<RefFeed | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [loadingMore, setLoadingMore] = useState(false);

  useEffect(() => {
    async function fetchData() {
      try {
        const data = await apiGet<RefFeed>(
          "/references?" +
            new URLSearchParams({
              category_slug: filters.category_slug,
              style_tag: filters.style_tag || "",
              q: filters.q || "",
              page: String(filters.page),
              limit: String(filters.limit),
            }),
        );
        setData(data);
        setPage(1);
        setError(null);
      } catch {
        setError("Gagal memuat referensi");
      }
    }
    void fetchData();
  }, [filters]);

  async function loadMore() {
    if (loadingMore || !data) return;
    setLoadingMore(true);
    try {
      const next = await apiGet<RefFeed>(
        "/references?" +
          new URLSearchParams({
            category_slug: filters.category_slug,
            style_tag: filters.style_tag || "",
            q: filters.q || "",
            page: String(page + 1),
            limit: String(filters.limit),
          }),
      );
      const seen = new Set(data.items.map((item) => item.id));
      const fresh = (next.items ?? []).filter((item) => !seen.has(item.id));
      setData({ ...next, items: [...data.items, ...fresh] });
      setPage(page + 1);
    } catch {
      setError("Gagal memuat referensi");
    } finally {
      setLoadingMore(false);
    }
  }

  if (error) return <div className="p-4 text-red-300">Error loading references</div>;
  if (!data) return <div className="p-4 text-slate-400">Loading references...</div>;

  const { items, total, categories } = data;

  return (
    <div className="p-6">
      <ReferenceFiltersUI initial={{ category_slug: filters.category_slug, style_tag: filters.style_tag, q: filters.q, page: filters.page, limit: filters.limit }} />

      <div className="mt-6 grid grid-cols-2 md:grid-cols-3 gap-4">
        {items.map((item) => (
          <div
            key={item.id}
            draggable
            onDragStart={(e) => e.dataTransfer.setData("text/asset-id", item.id)}
            className="rounded-xl border border-slate-800 bg-slate-950/60 hover:bg-slate-900 transition p-3 cursor-pointer min-h-[120px]"
          >
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={item.thumbnail_url}
              alt={item.caption_text}
              className="w-full h-24 object-cover rounded border border-slate-700"
            />
            <div className="mt-2 text-xs text-slate-300">
              <strong>{item.caption_text}</strong>{' '}
              <span className="text-[10px]">{item.category_slug}</span>
            </div>
            <button
              type="button"
              onClick={() => window.dispatchEvent(new CustomEvent("reference-selected", { detail: item }))}
              className="mt-2 rounded border border-sky-700 px-2 py-1 text-xs text-sky-300 hover:bg-sky-500/10"
            >
              Gunakan
            </button>
          </div>
        ))}
      </div>

      {/* Category chips below the grid */}
      <div className="mt-6 grid grid-cols-4 gap-2 text-xs uppercase tracking-wider text-slate-400">
        {categories.map((cat) => (
          <div key={cat.slug} className="border rounded px-2 py-1 hover:bg-slate-900 transition">
            {cat.slug} ({cat.count})
          </div>
        ))}
      </div>

      {total === 0 && <p className="mt-4 text-slate-500">Tidak ada referensi sesuai filter</p>}

      {items.length < total && (
        <div className="mt-4 flex justify-center">
          <button
            type="button"
            disabled={loadingMore}
            onClick={() => void loadMore()}
            className="rounded-full border border-sky-700 px-5 py-1.5 text-xs text-sky-300 hover:bg-sky-500/10 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {loadingMore ? "Memuat…" : `Muat Lebih Banyak (${items.length} dari ${total})`}
          </button>
        </div>
      )}
    </div>
  );
}