"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ReferenceFiltersUI } from "@/components/ReferenceFilters";
import { RefFeed, Reference, useReferenceFilters } from "@/components/ReferenceFilters";
import { serverGet } from "@/lib/server-api";
import { dataUrlToBlob, downloadDataUrl } from "@/lib/canvas-export";

export default function ReferencesPage() {
  const [filters, setFilters] = useState<{
    category_slug: string;
    style_tag: string | null;
    q: string;
    page: number;
    limit: number;
  }>({ category_slug: "", style_tag: null, q: "", page: 1, limit: 60 });
  const [data, setData] = useState<RefFeed | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function fetchData() {
      const data = await serverGet<RefFeed>("/references?" + new URLSearchParams({
        category_slug: filters.category_slug,
        style_tag: filters.style_tag || "",
        q: filters.q || "",
        page: String(filters.page),
        limit: String(filters.limit),
      }));
      if (!data) {
        setError("Error loading references");
      } else {
        setData(data);
      }
    }
    void fetchData();
  }, [filters]);

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const assetId = e.dataTransfer.getData("text/asset-id");
    // Could navigate to project with this asset pre-loaded
  };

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
    </div>
  );
}
