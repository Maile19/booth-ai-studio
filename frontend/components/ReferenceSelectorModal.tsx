/* eslint-disable */
"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
} from "react";

import { apiDelete, apiGet, applyReference, type ProjectDetail } from "@/lib/api";
import { LIGHTING_PRESETS } from "@/lib/canvas";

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
  category_slugs?: string[];
  primary_style_slug?: string | null;
  lighting_profile?: string | null;
  prompt_blueprint?: string | null;
  quality_score?: number | null;
};

type TaxonomyCategory = {
  id: number;
  slug: string;
  name: string;
  name_id: string;
  description?: string | null;
  approved_count: number;
};

type TaxonomyData = Partial<
  Record<"style" | "layout" | "structure" | "industry" | "size", TaxonomyCategory[]>
>;

type DimensionKey = "layout" | "structure" | "industry" | "size";

const DIMENSION_FILTERS: { key: DimensionKey; label: string; param: string }[] = [
  { key: "layout", label: "Layout", param: "layout" },
  { key: "structure", label: "Struktur", param: "structure" },
  { key: "industry", label: "Industri", param: "industry" },
  { key: "size", label: "Ukuran", param: "size" },
];

const LIGHTING_OPTIONS = [
  { value: "", label: "Semua pencahayaan" },
  ...LIGHTING_PRESETS.map((preset) => ({ value: preset.value, label: preset.label })),
];

type Props = {
  projectId: string;
  isOpen: boolean;
  isAdmin?: boolean;
  onClose: () => void;
  onApplied: (reference: ReferenceItem, detail: ProjectDetail) => void;
  onDeleted?: (referenceId: string) => void;
};

const PAGE_LIMIT = 24;

function SkeletonCard() {
  return (
    <div className="overflow-hidden rounded-2xl border border-white/5 bg-white/[0.02]">
      <div className="aspect-[4/3] animate-pulse bg-white/[0.04]" />
      <div className="space-y-2 p-3">
        <div className="h-3 w-1/3 animate-pulse rounded-full bg-white/[0.06]" />
        <div className="h-3 w-full animate-pulse rounded bg-white/[0.05]" />
        <div className="h-3 w-2/3 animate-pulse rounded bg-white/[0.05]" />
      </div>
    </div>
  );
}

export function ReferenceSelectorModal({
  projectId,
  isOpen,
  isAdmin = false,
  onClose,
  onApplied,
  onDeleted,
}: Props) {
  const [items, setItems] = useState<ReferenceItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [taxonomy, setTaxonomy] = useState<TaxonomyData>({});
  const [taxonomyLoading, setTaxonomyLoading] = useState(true);
  const [taxonomyError, setTaxonomyError] = useState<string | null>(null);

  const [style, setStyle] = useState("");
  const [layout, setLayout] = useState("");
  const [structure, setStructure] = useState("");
  const [industry, setIndustry] = useState("");
  const [size, setSize] = useState("");
  const [lightingProfile, setLightingProfile] = useState("");
  const [qInput, setQInput] = useState("");
  const [q, setQ] = useState("");

  const [loading, setLoading] = useState(false);
  const [applyingId, setApplyingId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const deleteBusy = useRef<string | null>(null);

  const loadTaxonomy = useCallback(async () => {
    setTaxonomyLoading(true);
    setTaxonomyError(null);
    try {
      const data = await apiGet<TaxonomyData>("/taxonomy/reference-categories");
      setTaxonomy(data);
    } catch (err) {
      setTaxonomyError(err instanceof Error ? err.message : "Gagal memuat taksonomi");
    } finally {
      setTaxonomyLoading(false);
    }
  }, []);

  useEffect(() => {
    if (isOpen) void loadTaxonomy();
  }, [isOpen, loadTaxonomy]);

  // Debounce 300 ms agar pencarian tidak membanjiri API.
  useEffect(() => {
    const timer = setTimeout(() => setQ(qInput.trim()), 300);
    return () => clearTimeout(timer);
  }, [qInput]);

  const loadReferences = useCallback(async (targetPage: number) => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({ limit: String(PAGE_LIMIT), page: String(targetPage) });
      if (style) params.set("style", style);
      if (layout) params.set("layout", layout);
      if (structure) params.set("structure", structure);
      if (industry) params.set("industry", industry);
      if (size) params.set("size", size);
      if (lightingProfile) params.set("lighting_profile", lightingProfile);
      if (q) params.set("q", q);

      const res = await apiGet<{ items: ReferenceItem[]; total: number }>(
        `/references?${params.toString()}`,
      );
      // Ganti halaman (bukan akumulasi): DOM tak pernah menampung ratusan img.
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
  }, [style, layout, structure, industry, size, lightingProfile, q]);

  useEffect(() => {
    if (isOpen) void loadReferences(1);
  }, [isOpen, loadReferences]);

  const totalPages = Math.max(1, Math.ceil(total / PAGE_LIMIT));

  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    if (!isOpen) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onCloseRef.current();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [isOpen]);

  const styleOptions = useMemo(() => {
    const styles = taxonomy.style ?? [];
    const allCount = styles.reduce((sum, item) => sum + item.approved_count, 0);
    return [
      { slug: "", label: "Semua", count: allCount },
      ...styles.map((item) => ({ slug: item.slug, label: item.name_id, count: item.approved_count })),
    ];
  }, [taxonomy]);

  const styleBySlug = useMemo(() => {
    const map: Record<string, TaxonomyCategory> = {};
    for (const item of taxonomy.style ?? []) map[item.slug] = item;
    return map;
  }, [taxonomy]);

  function resolvePrimaryStyle(reference: ReferenceItem): string {
    const found = (reference.category_slugs ?? []).find((slug) => Boolean(styleBySlug[slug]));
    return found ?? reference.primary_style_slug ?? reference.category_slug;
  }

  function secondaryTags(reference: ReferenceItem): string[] {
    const primary = resolvePrimaryStyle(reference);
    const fromSlugs = (reference.category_slugs ?? []).filter(
      (slug) => slug !== primary && !styleBySlug[slug],
    );
    // Marker audit internal tidak pernah tampil sebagai chip publik.
    const fromTags = (reference.style_tags ?? []).filter(
      (tag) => tag !== primary && tag !== "vision_bypassed",
    );
    return Array.from(new Set([...fromSlugs, ...fromTags])).slice(0, 3);
  }

  function resetFilters() {
    setStyle("");
    setLayout("");
    setStructure("");
    setIndustry("");
    setSize("");
    setLightingProfile("");
    setQInput("");
    setQ("");
  }

  function setDimension(key: DimensionKey, value: string) {
    if (key === "layout") setLayout(value);
    if (key === "structure") setStructure(value);
    if (key === "industry") setIndustry(value);
    if (key === "size") setSize(value);
  }

  async function handleApply(reference: ReferenceItem) {
    if (applyingId) return;
    setApplyingId(reference.id);
    setError(null);
    try {
      const detail = await applyReference(projectId, reference.id);
      onApplied(reference, detail);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Gagal menerapkan referensi");
    } finally {
      setApplyingId(null);
    }
  }

  async function handleDelete(
    event: ReactMouseEvent | ReactKeyboardEvent,
    reference: ReferenceItem,
  ): Promise<void> {
    event.preventDefault();
    event.stopPropagation();
    if (deleteBusy.current) return;
    const label = reference.caption_text || reference.id;
    if (!window.confirm(`Hapus referensi "${label}"? Tindakan ini tidak dapat dibatalkan.`)) {
      return;
    }
    deleteBusy.current = reference.id;
    setDeletingId(reference.id);
    setError(null);
    try {
      await apiDelete(`/admin/references/${reference.id}`);
      setItems((prev) => prev.filter((item) => item.id !== reference.id));
      setTotal((prev) => Math.max(0, prev - 1));
      onDeleted?.(reference.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Gagal menghapus referensi");
    } finally {
      deleteBusy.current = null;
      setDeletingId(null);
    }
  }

  if (!isOpen) return null;

  return (
    <div
      className="fixed inset-0 z-[70] flex h-[100dvh] w-full items-center justify-center bg-[#05050A]/85 p-0 backdrop-blur-xl md:p-4"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="flex h-[100dvh] w-full max-w-none flex-col overflow-hidden border border-white/10 bg-[#05050A]/90 shadow-[0_0_120px_rgba(0,240,255,0.12)] backdrop-blur-2xl md:h-[96dvh] md:max-w-6xl md:rounded-3xl">
        <div className="flex shrink-0 flex-wrap items-start justify-between gap-3 border-b border-white/10 bg-gradient-to-r from-cyan-400/[0.07] via-transparent to-fuchsia-400/[0.07] px-3 py-2 md:px-5 md:py-3">
          <div>
            <h3 className="flex items-center gap-2 text-base font-bold text-[#F8FAFC]">
              <span className="h-2 w-2 rounded-full bg-gradient-to-r from-cyan-300 to-fuchsia-400 shadow-[0_0_12px_#00F0FF]" />
              Pilih Referensi
            </h3>
            <p className="mt-0.5 text-[10px] text-slate-400 md:mt-1 md:text-xs">
              {taxonomyLoading
                ? "Memuat taksonomi…"
                : `${total} referensi kurasi · klik kartu untuk menerapkan ke Base Kanvas`}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-full border border-white/10 px-3 py-1.5 text-[11px] font-semibold text-slate-300 transition hover:border-white/25 hover:bg-white/5 hover:text-white"
          >
            ✕ Tutup
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-3 py-3 sm:px-5">
          <div className="mx-auto flex w-full max-w-2xl flex-col gap-3 border-b border-white/10 pb-4 md:max-w-3xl">
          <div className="flex gap-2 overflow-x-auto pb-1 [-ms-overflow-style:none] [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            {styleOptions.map((option) => (
              <button
                key={option.slug || "all"}
                type="button"
                onClick={() => setStyle(option.slug)}
                className={`shrink-0 rounded-full px-3 py-1.5 text-[11px] font-semibold transition ${
                  style === option.slug
                    ? "bg-gradient-to-r from-cyan-400/20 via-sky-500/20 to-fuchsia-400/20 text-white ring-1 ring-inset ring-cyan-300/60 shadow-[0_0_24px_rgba(0,240,255,0.18)]"
                    : "border border-white/10 bg-white/[0.03] text-slate-400 hover:border-cyan-300/30 hover:text-slate-200"
                }`}
              >
                {option.label}
                <span
                  className={`ml-1.5 font-mono text-[10px] ${
                    style === option.slug ? "text-cyan-200" : "text-slate-500"
                  }`}
                >
                  {option.count}
                </span>
              </button>
            ))}
          </div>

          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
            {DIMENSION_FILTERS.map(({ key, label }) => {
              const value =
                key === "layout"
                  ? layout
                  : key === "structure"
                    ? structure
                    : key === "industry"
                      ? industry
                      : size;
              return (
                <label key={key} className="flex flex-col gap-1">
                  <span className="text-[9px] uppercase tracking-wider text-slate-500">{label}</span>
                  <select
                    value={value}
                    onChange={(event) => setDimension(key, event.target.value)}
                    className="w-full truncate rounded-xl border border-white/10 bg-[#0B0E18] px-2 py-2 text-[11px] text-slate-200 outline-none transition focus:border-cyan-300/60"
                  >
                    <option value="">Semua</option>
                    {(taxonomy[key] ?? []).map((item) => (
                      <option key={item.slug} value={item.slug}>
                        {item.name_id}
                      </option>
                    ))}
                  </select>
                </label>
              );
            })}
            <label className="flex flex-col gap-1">
              <span className="text-[9px] uppercase tracking-wider text-slate-500">Pencahayaan</span>
              <select
                value={lightingProfile}
                onChange={(event) => setLightingProfile(event.target.value)}
                className="w-full truncate rounded-xl border border-white/10 bg-[#0B0E18] px-2 py-2 text-[11px] text-slate-200 outline-none transition focus:border-cyan-300/60"
              >
                {LIGHTING_OPTIONS.map((option) => (
                  <option key={option.value || "all"} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <div className="relative flex-1">
              <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-xs text-slate-500">
                ⌕
              </span>
              <input
                type="text"
                value={qInput}
                onChange={(event) => setQInput(event.target.value)}
                placeholder="Cari caption, tag, atau blueprint… (300 ms)"
                className="w-full rounded-xl border border-white/10 bg-[#0B0E18] py-2 pl-9 pr-3 text-xs text-slate-100 placeholder:text-slate-500 focus:border-cyan-300/60 focus:outline-none"
              />
            </div>
            <button
              type="button"
              onClick={resetFilters}
              className="shrink-0 rounded-xl border border-white/10 px-3 py-2 text-[11px] font-semibold text-slate-300 transition hover:border-fuchsia-300/40 hover:text-white"
            >
              Reset Filter
            </button>
          </div>

          {taxonomyError && (
            <p className="text-[11px] text-amber-300">
              Taksonomi gagal dimuat: {taxonomyError}{" "}
              <button type="button" onClick={loadTaxonomy} className="underline">
                Coba lagi
              </button>
            </p>
          )}
        </div>

          {loading ? (
            <div className="mx-auto grid w-full max-w-2xl grid-cols-1 gap-4 md:max-w-3xl">
              {Array.from({ length: 8 }).map((_, index) => (
                <SkeletonCard key={index} />
              ))}
            </div>
          ) : error ? (
            <div className="mx-auto flex w-full max-w-2xl flex-col items-center gap-3 rounded-2xl border border-red-400/20 bg-red-500/10 px-6 py-14 text-center md:max-w-3xl">
              <p className="text-sm text-red-200">{error}</p>
              <button
                type="button"
                onClick={() => void loadReferences(1)}
                className="rounded-full border border-red-300/30 px-4 py-1.5 text-[11px] font-semibold text-red-100 transition hover:bg-red-400/10"
              >
                Coba lagi
              </button>
            </div>
          ) : items.length === 0 ? (
            <div className="mx-auto flex w-full max-w-2xl flex-col items-center justify-center gap-2 py-16 text-center md:max-w-3xl">
              <div className="text-3xl text-slate-600">◇</div>
              <p className="text-sm font-semibold text-slate-200">
                Tidak ada referensi dengan filter ini
              </p>
              <p className="max-w-sm text-xs leading-relaxed text-slate-500">
                Coba longgarkan filter atau reset untuk melihat seluruh koleksi.
              </p>
              <button
                type="button"
                onClick={resetFilters}
                className="mt-2 rounded-full border border-cyan-300/30 px-4 py-1.5 text-[11px] font-semibold text-cyan-200 transition hover:bg-cyan-400/10"
              >
                Reset Filter
              </button>
            </div>
          ) : (
            <div className="mx-auto grid w-full max-w-2xl grid-cols-1 gap-4 md:max-w-3xl">
              {items.map((reference) => {
                const primarySlug = resolvePrimaryStyle(reference);
                const primary = styleBySlug[primarySlug];
                const tags = secondaryTags(reference);
                return (
                  <article
                    key={reference.id}
                    role="button"
                    tabIndex={0}
                    onClick={() => void handleApply(reference)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        void handleApply(reference);
                      }
                    }}
                    aria-label={`Terapkan referensi ${reference.caption_text || primarySlug}`}
                    className="group relative flex flex-col overflow-hidden rounded-2xl border border-white/10 bg-white/[0.03] text-left transition hover:-translate-y-0.5 hover:border-cyan-300/50 hover:shadow-[0_0_32px_rgba(0,240,255,0.18)] focus:border-cyan-300/70 focus:outline-none disabled:opacity-60"
                  >
                    {isAdmin && (
                      <button
                        type="button"
                        aria-label={`Hapus referensi ${reference.caption_text || reference.id}`}
                        disabled={deletingId === reference.id}
                        onClick={(event) => void handleDelete(event, reference)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter" || event.key === " ") {
                            void handleDelete(event, reference);
                          }
                        }}
                        className="absolute right-2 top-2 z-10 rounded-lg border border-white/15 bg-[#05050A]/85 px-2 py-1 text-[10px] font-semibold text-slate-200 backdrop-blur-sm transition hover:border-rose-400/60 hover:text-rose-200 disabled:opacity-50"
                      >
                        {deletingId === reference.id ? "…" : "Hapus"}
                      </button>
                    )}
                    <div className="relative aspect-[4/3] overflow-hidden bg-slate-950">
                      <img
                        src={reference.thumbnail_url || reference.image_url}
                        alt={reference.caption_text || primarySlug}
                        loading="lazy"
                        decoding="async"
                        className="h-full w-full object-contain transition duration-500 group-hover:scale-105"
                      />
                      <div className="absolute inset-0 bg-gradient-to-t from-[#05050A]/85 via-transparent to-transparent" />
                      {applyingId === reference.id && (
                        <div className="absolute inset-x-0 bottom-0 flex items-center gap-2 bg-[#05050A]/85 px-3 py-2 backdrop-blur-sm">
                          <img
                            src={reference.thumbnail_url || reference.image_url}
                            alt=""
                            aria-hidden="true"
                            loading="lazy"
                            decoding="async"
                            className="h-8 w-8 shrink-0 rounded-lg border border-cyan-300/30 bg-slate-950 object-cover"
                          />
                          <span className="h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-cyan-300/30 border-t-cyan-100" />
                          <span className="text-left text-[10px] font-semibold leading-snug text-cyan-100">
                            Memproses 2 tahap: membersihkan isi booth &amp; menyusun tampak depan…
                          </span>
                        </div>
                      )}
                    </div>

                    <div className="flex flex-1 flex-col gap-2 p-3">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="rounded-full bg-gradient-to-r from-cyan-400/15 to-fuchsia-400/15 px-2 py-0.5 text-[10px] font-semibold text-cyan-100 ring-1 ring-inset ring-cyan-300/25">
                          {primary?.name_id ?? primarySlug}
                        </span>
                        {tags.map((tag) => (
                          <span
                            key={tag}
                            className="rounded-full border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[10px] text-slate-400"
                          >
                            {tag}
                          </span>
                        ))}
                      </div>
                      <p className="line-clamp-2 text-xs font-medium leading-relaxed text-slate-200">
                        {reference.caption_text || "Tanpa judul"}
                      </p>
                      <span
                        className={`mt-auto block w-full rounded-full border px-2 py-2 text-center text-[11px] font-bold ${
                          applyingId === reference.id
                            ? "border-cyan-300/40 bg-cyan-400/10 text-cyan-100"
                            : "border-cyan-300/20 bg-cyan-400/10 text-cyan-200 group-hover:border-cyan-200/50 group-hover:bg-cyan-400/20"
                        }`}
                      >
                        {applyingId === reference.id ? "⏳ Memproses 2 tahap…" : "Terapkan Referensi"}
                      </span>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </div>

        {totalPages > 1 && (
          <div className="flex shrink-0 flex-wrap items-center justify-center gap-2 px-3 pb-1 md:px-5">
            <button
              type="button"
              disabled={loading || page <= 1}
              onClick={() => void loadReferences(page - 1)}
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
              disabled={loading || page >= totalPages}
              onClick={() => void loadReferences(page + 1)}
              className="rounded-full border border-white/10 bg-white/[0.03] px-4 py-1.5 text-[11px] font-semibold text-slate-200 transition hover:border-cyan-300/40 disabled:cursor-not-allowed disabled:opacity-40"
            >
              Next »
            </button>
          </div>
        )}
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-white/10 px-3 py-2 text-[10px] text-slate-500 md:px-5 md:py-3 md:text-[11px]">
          <span>{loading ? "Memuat…" : `${items.length} dari ${total} referensi`}</span>
          <span className="font-mono text-[10px] uppercase tracking-wider text-slate-600">
            Material You · Neon
          </span>
        </div>
      </div>
    </div>
  );
}