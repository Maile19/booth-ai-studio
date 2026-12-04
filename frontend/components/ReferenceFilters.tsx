"use client";

import { useCallback, useMemo, useState } from "react";

export type ReferenceFilter = {
  category_slug: string;
  style_tag: string | null;
  q: string;
  page: number;
  limit: number;
};

export type Reference = {
  id: string;
  source_url: string;
  image_url: string;
  thumbnail_url: string;
  category_slug: string;
  style_tags: string[];
  color_palette: string[];
  resolution: string;
  caption_text: string;
  status: "pending" | "approved" | "rejected";
  used_for_training: boolean;
};

export type RefFeed = {
  items: Reference[];
  total: number;
  page: number;
  limit: number;
  categories: { slug: string; label: string; count: number }[];
};

const REF_OPTIONS = [
  { label: "Tech Minimalist", value: "tech-minimalist" },
  { label: "F&B Industrial", value: "fnb-industrial" },
  { label: "Luxury Cosmetic", value: "luxury-cosmetic" },
  { label: "Automotive", value: "automotive" },
];

export function useReferenceFilters(initial: ReferenceFilter) {
  const [filters, setFilters] = useState<ReferenceFilter>(initial);
  const [options, setOptions] = useState<{ slug: string; label: string; count: number }[]>([]);

  const applyFilters = useMemo(() => {
    const params = new URLSearchParams();
    if (filters.category_slug) params.append("category_slug", filters.category_slug);
    if (filters.style_tag) params.append("style_tag", filters.style_tag);
    if (filters.q) params.append("q", filters.q);
    params.append("page", String(filters.page));
    params.append("limit", String(filters.limit));
    return params.toString();
  }, [filters]);

  const setCategory = useCallback((slug: string) => {
    setFilters((f) => ({ ...f, category_slug: slug, page: 1 }));
  }, []);

  const setStyleTag = useCallback((tag: string | null) => {
    setFilters((f) => ({ ...f, style_tag: tag, page: 1 }));
  }, []);

  const setQ = useCallback((q: string) => {
    setFilters((f) => ({ ...f, q, page: 1 }));
  }, []);

  const setPage = useCallback((page: number) => {
    setFilters((f) => ({ ...f, page }));
  }, []);

  const setLimit = useCallback((limit: number) => {
    setFilters((f) => ({ ...f, limit }));
  }, []);

  return {
    filters,
    applyFilters,
    setCategory,
    setStyleTag,
    setQ,
    setPage,
    setLimit,
    options,
    REF_OPTIONS,
  };
}

export function ReferenceFiltersUI({ initial }: { initial: ReferenceFilter }) {
  const { filters, applyFilters, setCategory, setStyleTag, setQ, setPage, setLimit, options, REF_OPTIONS } = useReferenceFilters(initial);

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/40 p-3 mb-4">
      <p className="text-[10px] uppercase tracking-widest text-slate-400">Filter</p>
      <div className="flex flex-wrap items-center gap-2 mt-2">
        <select
          value={filters.category_slug || ""}
          onChange={(e) => setCategory(e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-300"
        >
          <option value="">All Categories</option>
          {REF_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
        <select
          value={filters.style_tag || ""}
          onChange={(e) => setStyleTag(e.target.value === "" ? null : e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-300"
        >
          <option value="">All Tags</option>
        </select>
        <input
          type="text"
          value={filters.q || ""}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Cari referensi..."
          className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-300 flex-1"
        />
        <div className="flex items-center gap-2">
          <button
            onClick={() => setPage(filters.page - 1)}
            disabled={filters.page <= 1}
            className="rounded border border-slate-700 px-2 py-1 text-xs text-slate-300"
          >
            Previous
          </button>
          <span className="mx-2 text-xs text-slate-400">Page {filters.page}</span>
          <button
            onClick={() => setPage(filters.page + 1)}
            className="rounded border border-slate-700 px-2 py-1 text-xs text-slate-300"
          >
            Next
          </button>
        </div>
      </div>
    </div>
  );
}
