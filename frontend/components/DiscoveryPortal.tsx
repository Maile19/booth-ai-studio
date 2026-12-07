"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { PreprocessModal } from "@/components/PreprocessModal";
import type { ReferenceItem } from "@/components/ReferenceSelectorModal";
import { HARVEST_KEYWORD_CATEGORIES } from "@/lib/harvesterKeywords";
import { apiGet, type Project } from "@/lib/api";

const PAGE_SIZE = 24;
const SEARCH_DEBOUNCE_MS = 300;

type StyleOption = {
  slug: string;
  name_id: string;
  approved_count: number;
};

type DiscoveryPortalProps = {
  projects: Project[];
};

type ChipCategory = (typeof HARVEST_KEYWORD_CATEGORIES)[number]["id"] | "all";

/** Portal pencarian katalog referensi gaya Google Search (read-only katalog). */
export function DiscoveryPortal({ projects }: DiscoveryPortalProps) {
  const [items, setItems] = useState<ReferenceItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [qInput, setQInput] = useState("");
  const [q, setQ] = useState("");
  const [chipCategory, setChipCategory] = useState<ChipCategory>("all");
  const [style, setStyle] = useState("");
  const [styleOptions, setStyleOptions] = useState<StyleOption[]>([]);
  const [selected, setSelected] = useState<ReferenceItem | null>(null);
  const gridTopRef = useRef<HTMLDivElement>(null);
  const firstPageRender = useRef(true);

  useEffect(() => {
    let cancelled = false;
    apiGet<Record<string, StyleOption[]>>("/taxonomy/reference-categories")
      .then((data) => {
        if (!cancelled) setStyleOptions(data?.style ?? []);
      })
      .catch(() => {
        if (!cancelled) setStyleOptions([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      const trimmed = qInput.trim();
      setQ((prev) => (prev === trimmed ? prev : trimmed));
    }, SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [qInput]);

  const loadPage = useCallback(
    async (targetPage: number) => {
      setLoading(true);
      setError(null);
      try {
        const params = new URLSearchParams({
          limit: String(PAGE_SIZE),
          page: String(targetPage),
        });
        if (style) params.set("style", style);
        if (q) params.set("q", q);
        const res = await apiGet<{ items: ReferenceItem[]; total: number }>(
          `/references?${params.toString()}`,
        );
        // Ganti halaman (bukan akumulasi).
        setItems(Array.isArray(res.items) ? res.items : []);
        setTotal(res.total ?? 0);
        setPage(targetPage);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Gagal memuat referensi");
        setItems([]);
        setTotal(0);
      } finally {
        setLoading(false);
      }
    },
    [style, q],
  );

  useEffect(() => {
    void loadPage(1);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- muat ulang saat filter berubah
  }, [loadPage]);

  useEffect(() => {
    if (firstPageRender.current) {
      firstPageRender.current = false;
      return;
    }
    gridTopRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [page]);

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const hasPrev = page > 1;
  const hasNext = page < totalPages;
  const rangeStart = total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const rangeEnd = Math.min(page * PAGE_SIZE, total);
  const visibleCategories =
    chipCategory === "all"
      ? HARVEST_KEYWORD_CATEGORIES
      : HARVEST_KEYWORD_CATEGORIES.filter((category) => category.id === chipCategory);

  function pickKeyword(keyword: string) {
    setQInput(keyword);
    setQ(keyword);
  }

  function resetAll() {
    setQInput("");
    setQ("");
    setStyle("");
    setChipCategory("all");
  }

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-6 px-4 py-10 sm:px-6">
      <header className="flex flex-col items-center gap-2 pt-6 text-center">
        <p className="font-mono text-[10px] uppercase tracking-[0.25em] text-cyan-200/80">
          Booth Canvas · Precision Layout &amp; AI Studio
        </p>
        <h1 className="text-3xl font-semibold tracking-tight text-slate-50 sm:text-4xl">
          Cari Referensi Booth Pameran
        </h1>
        <p className="max-w-xl text-xs leading-relaxed text-slate-400">
          Jelajahi {total > 0 ? total : "ratusan"} booth pameran terkurasi — klik gambar
          untuk memprosesnya langsung ke studio kanvas.
        </p>
      </header>

      <div className="mx-auto flex w-full max-w-2xl flex-col gap-3">
        <div className="flex flex-col gap-2 sm:flex-row">
          <div className="relative flex-1">
            <span className="pointer-events-none absolute left-4 top-1/2 -translate-y-1/2 text-sm text-slate-500">
              ⌕
            </span>
            <input
              type="text"
              value={qInput}
              onChange={(event) => setQInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  setQ(qInput.trim());
                }
              }}
              placeholder="Cari booth… mis. curved island booth"
              aria-label="Cari referensi booth"
              className="w-full rounded-2xl border border-white/10 bg-[#0B0E18] py-3 pl-11 pr-4 text-sm text-slate-100 placeholder:text-slate-600 outline-none transition focus:border-cyan-300/60"
            />
          </div>
          <select
            value={style}
            onChange={(event) => {
              setStyle(event.target.value);
            }}
            aria-label="Filter style"
            className="w-full truncate rounded-2xl border border-white/10 bg-[#0B0E18] px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-cyan-300/60 sm:w-48"
          >
            <option value="">Semua style</option>
            {styleOptions.map((item) => (
              <option key={item.slug} value={item.slug}>
                {item.name_id}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-wrap justify-center gap-1.5">
          <CategoryPill
            active={chipCategory === "all"}
            label="Semua"
            onClick={() => setChipCategory("all")}
          />
          {HARVEST_KEYWORD_CATEGORIES.map((category) => (
            <CategoryPill
              key={category.id}
              active={chipCategory === category.id}
              label={category.label}
              onClick={() => setChipCategory(category.id)}
            />
          ))}
        </div>

        <div className="max-h-36 overflow-y-auto rounded-2xl border border-white/10 bg-white/[0.015] p-2">
          {visibleCategories.map((category) => (
            <div key={category.id} className="mb-2 last:mb-0">
              <p className="px-2 pb-1 font-mono text-[9px] uppercase tracking-widest text-slate-500">
                {category.label}
              </p>
              <div className="flex flex-wrap gap-1.5 px-1 pb-1">
                {category.keywords.map((keyword) => (
                  <button
                    key={keyword}
                    type="button"
                    onClick={() => pickKeyword(keyword)}
                    className={`rounded-full border px-2.5 py-1 text-[10px] font-medium transition active:scale-[0.98] ${
                      q === keyword
                        ? "border-cyan-300/60 bg-cyan-400/15 text-cyan-100"
                        : "border-white/10 bg-white/[0.03] text-slate-300 hover:border-white/25 hover:text-white"
                    }`}
                  >
                    {keyword}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>

        {(q || style) && (
          <div className="flex justify-center">
            <button
              type="button"
              onClick={resetAll}
              className="rounded-full border border-white/10 px-4 py-1.5 text-[11px] font-semibold text-slate-300 transition hover:border-white/25 hover:text-white"
            >
              Reset Filter
            </button>
          </div>
        )}
      </div>

      <div ref={gridTopRef} className="scroll-mt-24">
        {loading && items.length === 0 ? (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {Array.from({ length: 8 }).map((_, index) => (
              <div
                key={index}
                className="aspect-[4/3] animate-pulse rounded-2xl border border-white/10 bg-white/[0.03]"
              />
            ))}
          </div>
        ) : error ? (
          <div className="mx-auto flex w-full max-w-xl flex-col items-center gap-3 rounded-2xl border border-red-400/20 bg-red-500/10 px-6 py-10 text-center">
            <p className="text-sm text-red-200">{error}</p>
            <button
              type="button"
              onClick={() => void loadPage(1)}
              className="rounded-full border border-red-300/30 px-4 py-1.5 text-[11px] font-semibold text-red-100 transition hover:bg-red-400/10"
            >
              Coba lagi
            </button>
          </div>
        ) : items.length === 0 ? (
          <div className="mx-auto flex w-full max-w-xl flex-col items-center gap-2 rounded-2xl border border-dashed border-white/10 px-6 py-12 text-center">
            <div className="text-3xl text-slate-600">◇</div>
            <p className="text-sm font-semibold text-slate-200">
              Tidak ada booth yang cocok
            </p>
            <p className="max-w-sm text-[11px] leading-relaxed text-slate-500">
              Coba kata kunci lain atau reset filter untuk melihat seluruh katalog.
            </p>
            <button
              type="button"
              onClick={resetAll}
              className="mt-2 rounded-full border border-cyan-300/30 px-4 py-1.5 text-[11px] font-semibold text-cyan-100 transition hover:bg-cyan-400/10"
            >
              Reset Filter
            </button>
          </div>
        ) : (
          <>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {items.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setSelected(item)}
                  className="group overflow-hidden rounded-2xl border border-white/10 bg-white/[0.02] text-left transition hover:-translate-y-0.5 hover:border-cyan-300/50"
                >
                  <div className="relative aspect-[4/3] overflow-hidden bg-slate-950">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={item.thumbnail_url || item.image_url}
                      alt={item.caption_text || "Referensi booth"}
                      loading="lazy"
                      decoding="async"
                      className="h-full w-full object-cover transition duration-500 group-hover:scale-105"
                    />
                  </div>
                  <div className="p-3">
                    <p className="truncate text-[11px] font-semibold text-slate-200">
                      {item.caption_text || item.category_slug}
                    </p>
                    <p className="mt-0.5 font-mono text-[9px] uppercase tracking-wider text-slate-500">
                      {item.primary_style_slug || item.category_slug}
                    </p>
                  </div>
                </button>
              ))}
            </div>
            <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-white/10 pt-3 text-[10px] text-slate-500">
              <span className="notranslate" translate="no">
                <span>Menampilkan </span>
                {total === 0 ? (
                  <span>0 dari 0 referensi</span>
                ) : (
                  <>
                    <span>{rangeStart}</span>
                    <span>–</span>
                    <span>{rangeEnd}</span>
                    <span> dari </span>
                    <span>{total}</span>
                    <span> referensi</span>
                  </>
                )}
              </span>
            </div>
            {totalPages > 1 && (
              <div className="mt-3 flex flex-wrap items-center justify-center gap-2">
                <button
                  type="button"
                  disabled={!hasPrev || loading}
                  onClick={() => void loadPage(page - 1)}
                  className="rounded-full border border-white/10 bg-white/[0.03] px-4 py-1.5 text-[11px] font-semibold text-slate-200 transition hover:border-cyan-300/40 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  « Prev
                </button>
                <span className="notranslate font-mono text-[10px] text-slate-400" translate="no">
                  <span>Hal </span>
                  <span>{page}</span>
                  <span> / </span>
                  <span>{totalPages}</span>
                </span>
                <button
                  type="button"
                  disabled={!hasNext || loading}
                  onClick={() => void loadPage(page + 1)}
                  className="rounded-full border border-white/10 bg-white/[0.03] px-4 py-1.5 text-[11px] font-semibold text-slate-200 transition hover:border-cyan-300/40 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Next »
                </button>
              </div>
            )}
          </>
        )}
      </div>

      {selected && (
        <PreprocessModal
          reference={selected}
          projects={projects}
          onClose={() => setSelected(null)}
        />
      )}
    </div>
  );

}

function CategoryPill({
  active,
  label,
  onClick,
}: {
  active: boolean;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`rounded-full px-3 py-1.5 text-[11px] font-semibold transition active:scale-[0.98] ${
        active
          ? "bg-gradient-to-r from-cyan-400/20 via-sky-500/20 to-fuchsia-400/20 text-white ring-1 ring-inset ring-cyan-300/50"
          : "border border-white/10 bg-white/[0.025] text-slate-400 hover:border-white/25 hover:text-slate-200"
      }`}
    >
      {label}
    </button>
  );
}
