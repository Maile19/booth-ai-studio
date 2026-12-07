"use client";

import { useEffect, useState } from "react";
import { ReferenceFiltersUI } from "@/components/ReferenceFilters";
import { RefFeed } from "@/components/ReferenceFilters";
import { apiGet } from "@/lib/api";
import MetallicButton from "@/components/ui/button-metallic";

export default function ReferencesPage() {
  const [filters] = useState<{
    category_slug: string;
    style_tag: string | null;
    q: string;
    page: number;
    limit: number;
  }>({ category_slug: "", style_tag: null, q: "", page: 1, limit: 24 });
  const [data, setData] = useState<RefFeed | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [paging, setPaging] = useState(false);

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

  async function gotoPage(target: number) {
    if (paging) return;
    setPaging(true);
    try {
      const next = await apiGet<RefFeed>(
        "/references?" +
          new URLSearchParams({
            category_slug: filters.category_slug,
            style_tag: filters.style_tag || "",
            q: filters.q || "",
            page: String(target),
            limit: String(filters.limit),
          }),
      );
      // Ganti halaman (bukan akumulasi): DOM tak pernah menampung ratusan img.
      setData(next);
      setPage(target);
    } catch {
      setError("Gagal memuat referensi");
    } finally {
      setPaging(false);
    }
  }

  if (error) return <div className="p-4 text-red-300">Error loading references</div>;
  if (!data) return <div className="p-4 text-slate-400">Loading references...</div>;

  const { items, total, categories } = data;
  const totalPages = Math.max(1, Math.ceil(total / filters.limit));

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
              loading="lazy"
              decoding="async"
              className="w-full h-24 object-cover rounded border border-slate-700"
            />
            <div className="mt-2 text-xs text-slate-300">
              <strong>{item.caption_text}</strong>{' '}
              <span className="text-[10px]">{item.category_slug}</span>
            </div>
            <MetallicButton
              type="button"
              size="sm"
              onClick={() => window.dispatchEvent(new CustomEvent("reference-selected", { detail: item }))}
              className="mt-2"
            >
              Gunakan
            </MetallicButton>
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

      {totalPages > 1 && (
        <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
          <MetallicButton
            type="button"
            size="sm"
            disabled={paging || page <= 1}
            onClick={() => void gotoPage(page - 1)}
          >
            « Prev
          </MetallicButton>
          <span className="font-mono text-[11px] text-slate-400">
            Hal {page} / {totalPages} · {items.length} dari {total}
          </span>
          <MetallicButton
            type="button"
            size="sm"
            disabled={paging || page >= totalPages}
            onClick={() => void gotoPage(page + 1)}
          >
            Next »
          </MetallicButton>
        </div>
      )}
    </div>
  );
}