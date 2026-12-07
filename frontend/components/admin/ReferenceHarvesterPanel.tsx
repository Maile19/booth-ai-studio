"use client";

import {
  Component,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";

import {
  ApiError,
  apiDelete,
  apiGet,
  apiPostJson,
  apiSend,
  requireLogin,
} from "@/lib/api";
import { LIGHTING_PRESETS } from "@/lib/canvas";
import {
  HARVEST_KEYWORD_CATEGORIES,
  countKeywords,
  splitKeywords,
  toggleKeyword,
  type HarvestKeywordCategoryId,
} from "@/lib/harvesterKeywords";

/* ------------------------------------------------------------------ */
/* Types                                                               */
/* ------------------------------------------------------------------ */

type ReferenceStatus = "pending" | "approved" | "rejected";
type Dimension = "style" | "layout" | "structure" | "industry" | "size";
type StatusFilter = "all" | ReferenceStatus;
type HarvestMode = "all-styles" | "keywords" | "urls" | "upload";

type TaxonomyCategory = {
  id: number;
  slug: string;
  name: string;
  name_id: string;
  description?: string | null;
  approved_count?: number;
};

type TaxonomyData = Partial<Record<Dimension, TaxonomyCategory[]>>;

type AdminReference = {
  id: string;
  source_url: string | null;
  image_url: string;
  thumbnail_url: string | null;
  category_slug: string;
  style_tags: string[];
  color_palette: string[];
  resolution: string | null;
  caption_text: string | null;
  status: ReferenceStatus;
  used_for_training: boolean;
  category_slugs: string[];
  primary_style_slug: string | null;
  lighting_profile: string | null;
  prompt_blueprint: string | null;
  quality_score: number | null;
  phash: string | null;
  source_domain: string | null;
  created_at: string | null;
  updated_at: string | null;
};

/** Kontrak admin legacy masih mengembalikan beberapa field sebagai string JSON. */
type RawReference = Partial<Record<keyof AdminReference, unknown>> & { id?: string };

type RefFeed = {
  items: AdminReference[];
  total?: number;
  page?: number;
  limit?: number;
};

/** Query paginasi + filter server-side untuk grid moderasi admin. */
type RefsQuery = {
  status: StatusFilter;
  style: string;
  q: string;
  page: number;
  pageSize: number;
};

type RefsCounts = {
  all: number;
  pending: number;
  approved: number;
  rejected: number;
};

type RefsMeta = {
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  has_next: boolean;
  has_prev: boolean;
  counts: RefsCounts;
};

/** Envelope GET /admin/references (menggantikan array telanjang legacy). */
type AdminRefsEnvelope = {
  items: RawReference[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  has_next: boolean;
  has_prev: boolean;
  counts: RefsCounts;
};

const DEFAULT_REFS_QUERY: RefsQuery = {
  status: "all",
  style: "",
  q: "",
  page: 1,
  pageSize: 24,
};

const EMPTY_REFS_META: RefsMeta = {
  total: 0,
  page: 1,
  page_size: 24,
  total_pages: 0,
  has_next: false,
  has_prev: false,
  counts: { all: 0, pending: 0, approved: 0, rejected: 0 },
};

const PAGE_SIZE_OPTIONS = [24, 48, 60] as const;

type HarvestJob = {
  id: string;
  type: string;
  status: string;
  processed_count: number;
  approved_count: number;
  pending_count: number;
  rejected_count?: number;
  rejected_non_booth?: number;
  gateway_unavailable?: number;
  fail_open_count?: number;
  duplicate_count?: number;
  failed_count?: number;
  created_at?: string | null;
  updated_at?: string | null;
  error_log?: string | null;
};

type UploadResultItem = {
  filename: string;
  status: "created" | "duplicate" | "rejected_non_booth" | "pending_unverified" | "fail_open_approved" | "failed";
  reason?: string;
  id?: string;
};

type ToastKind = "success" | "error" | "info";
type Toast = { id: number; kind: ToastKind; title: string; message?: string };
type ToastPush = (kind: ToastKind, title: string, message?: string) => void;

type UploadProgress = {
  fileName: string;
  sent: number;
  total: number;
  state: "uploading" | "done" | "error";
};

type ReferencePatch = {
  caption_text?: string | null;
  status?: ReferenceStatus;
  lighting_profile?: string | null;
  prompt_blueprint?: string | null;
  /** Kolom backend berupa Text JSON. */
  category_slugs?: string;
};

type SaveResult = { ok: true } | { ok: false; error: string };

/* ------------------------------------------------------------------ */
/* Constants                                                           */
/* ------------------------------------------------------------------ */

const DIMENSIONS: Dimension[] = ["style", "layout", "structure", "industry", "size"];

const DIMENSION_LABELS: Record<Dimension, string> = {
  style: "Style",
  layout: "Layout",
  structure: "Struktur",
  industry: "Industri",
  size: "Ukuran",
};

const STATUS_FILTERS: { key: StatusFilter; label: string }[] = [
  { key: "all", label: "Semua" },
  { key: "pending", label: "Pending" },
  { key: "approved", label: "Approved" },
  { key: "rejected", label: "Rejected" },
];

const STATUS_STYLES: Record<
  ReferenceStatus,
  { badge: string; dot: string; label: string }
> = {
  pending: {
    badge: "border-amber-300/30 bg-amber-400/10 text-amber-100",
    dot: "bg-amber-300",
    label: "Pending",
  },
  approved: {
    badge: "border-emerald-300/30 bg-emerald-400/10 text-emerald-100",
    dot: "bg-emerald-300",
    label: "Approved",
  },
  rejected: {
    badge: "border-rose-300/30 bg-rose-400/10 text-rose-100",
    dot: "bg-rose-300",
    label: "Rejected",
  },
};

const JOB_STATUS_STYLES: Record<string, { badge: string; dot: string; label: string }> = {
  queued: {
    badge: "border-amber-300/30 bg-amber-400/10 text-amber-100",
    dot: "bg-amber-300",
    label: "Queued",
  },
  running: {
    badge: "border-cyan-300/40 bg-cyan-400/15 text-cyan-100",
    dot: "bg-cyan-300",
    label: "Running",
  },
  completed: {
    badge: "border-emerald-300/30 bg-emerald-400/10 text-emerald-100",
    dot: "bg-emerald-300",
    label: "Completed",
  },
  failed: {
    badge: "border-rose-300/30 bg-rose-400/10 text-rose-100",
    dot: "bg-rose-300",
    label: "Failed",
  },
  cancelled: {
    badge: "border-slate-300/30 bg-slate-400/10 text-slate-200",
    dot: "bg-slate-300",
    label: "Cancelled",
  },
};

const JOB_TYPE_LABELS: Record<string, string> = {
  all_styles: "Panen Semua Style",
  keyword: "Harvest Kata Kunci",
  url_ingest: "Ingest URL",
};

const MAX_UPLOAD_BYTES = 20 * 1024 * 1024;

/* ------------------------------------------------------------------ */
/* Helpers                                                             */
/* ------------------------------------------------------------------ */

function asString(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

function asNullableString(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value : null;
}

function asNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function asStringArray(value: unknown): string[] {
  if (Array.isArray(value)) {
    return value.filter((item): item is string => typeof item === "string");
  }
  if (typeof value === "string") {
    const trimmed = value.trim();
    if (!trimmed) return [];
    try {
      return asStringArray(JSON.parse(trimmed));
    } catch {
      return [trimmed];
    }
  }
  return [];
}

function normalizeReference(raw: RawReference): AdminReference {
  const statusRaw = asString(raw.status, "pending").toLowerCase();
  const status: ReferenceStatus =
    statusRaw === "approved" || statusRaw === "rejected" || statusRaw === "pending"
      ? statusRaw
      : "pending";

  const categorySlugs = asStringArray(raw.category_slugs);
  const primary = asString(raw.category_slug);

  return {
    id: asString(raw.id),
    source_url: asNullableString(raw.source_url),
    image_url: asString(raw.image_url),
    thumbnail_url: asNullableString(raw.thumbnail_url) ?? asNullableString(raw.image_url),
    category_slug: primary,
    style_tags: asStringArray(raw.style_tags),
    color_palette: asStringArray(raw.color_palette),
    resolution: asNullableString(raw.resolution),
    caption_text: asNullableString(raw.caption_text),
    status,
    used_for_training: raw.used_for_training === true,
    category_slugs: categorySlugs.length > 0 ? categorySlugs : primary ? [primary] : [],
    primary_style_slug: asNullableString(raw.primary_style_slug),
    lighting_profile: asNullableString(raw.lighting_profile),
    prompt_blueprint: asNullableString(raw.prompt_blueprint),
    quality_score: asNumber(raw.quality_score),
    phash: asNullableString(raw.phash),
    source_domain: asNullableString(raw.source_domain),
    created_at: asNullableString(raw.created_at),
    updated_at: asNullableString(raw.updated_at),
  };
}

function errorMessage(err: unknown): string {
  if (err instanceof Error && err.message) return err.message;
  if (typeof err === "string" && err) return err;
  return "Terjadi kesalahan tak terduga";
}

function formatDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("id-ID", {
    day: "2-digit",
    month: "short",
    year: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function resolveCategory(
  slug: string,
  taxonomy: TaxonomyData,
): { slug: string; name_id: string; dimension: Dimension | "unassigned" } {
  for (const dimension of DIMENSIONS) {
    const found = (taxonomy[dimension] ?? []).find((item) => item.slug === slug);
    if (found) {
      return {
        slug,
        name_id: found.name_id || found.name || slug,
        dimension,
      };
    }
  }
  return { slug, name_id: slug, dimension: "unassigned" };
}

/** Badge kebijakan khusus booth pameran; dipasang di semua jalur ingesti. */
function BoothOnlyBadge() {
  return (
    <span
      className="notranslate inline-flex items-center gap-1 rounded-full border border-emerald-300/30 bg-emerald-400/10 px-2 py-0.5 text-[9px] font-bold text-emerald-100"
      translate="no"
    >
      <span>Exhibition Booth Only</span>
    </span>
  );
}

function referenceCategories(
  ref: AdminReference,
  taxonomy: TaxonomyData,
): { slug: string; name_id: string; dimension: Dimension | "unassigned" }[] {
  const slugs = Array.from(
    new Set([...(ref.category_slugs ?? []), ref.category_slug].filter(Boolean)),
  );
  return slugs.map((slug) => resolveCategory(slug, taxonomy));
}

function isActiveJob(job: HarvestJob): boolean {
  return job.status === "queued" || job.status === "running";
}

/* ------------------------------------------------------------------ */
/* Icons                                                               */
/* ------------------------------------------------------------------ */

type IconName = "layers" | "tag" | "link" | "upload" | "refresh" | "sparkles" | "edit" | "trash" | "check" | "x" | "alert";

function Icon({ name, className = "h-4 w-4" }: { name: IconName; className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
    >
      {name === "layers" && (
        <>
          <path d="M12 3 3 8l9 5 9-5-9-5Z" />
          <path d="m3 12 9 5 9-5" />
          <path d="m3 16 9 5 9-5" />
        </>
      )}
      {name === "tag" && (
        <>
          <path d="M20.5 12.5 12.5 20.5a2.1 2.1 0 0 1-3 0L4 13.5V4h9.5l7 7.5Z" />
          <circle cx="8.5" cy="8.5" r="1.2" fill="currentColor" stroke="none" />
        </>
      )}
      {name === "link" && (
        <>
          <path d="M10 13a4.5 4.5 0 0 0 6.4 0l2.6-2.6a4.5 4.5 0 0 0-6.4-6.4l-1.4 1.4" />
          <path d="M14 11a4.5 4.5 0 0 0-6.4 0L5 13.6a4.5 4.5 0 0 0 6.4 6.4l1.4-1.4" />
        </>
      )}
      {name === "upload" && (
        <>
          <path d="M12 16V4" />
          <path d="m7 9 5-5 5 5" />
          <path d="M5 20h14" />
        </>
      )}
      {name === "refresh" && (
        <>
          <path d="M20 12a8 8 0 1 1-2.3-5.7" />
          <path d="M20 4v5h-5" />
        </>
      )}
      {name === "sparkles" && (
        <>
          <path d="m12 3 1.7 4.8L18.5 9.5l-4.8 1.7L12 16l-1.7-4.8L5.5 9.5l4.8-1.7L12 3Z" />
          <path d="M18.5 15.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8.8-2.2Z" />
        </>
      )}
      {name === "edit" && (
        <>
          <path d="M4 20h4l10.5-10.5a2.1 2.1 0 0 0-3-3L5 17v3Z" />
          <path d="m13.5 7.5 3 3" />
        </>
      )}
      {name === "trash" && (
        <>
          <path d="M4 7h16" />
          <path d="M9 7V5h6v2" />
          <path d="m6 7 1 13h10l1-13" />
          <path d="M10 11v6M14 11v6" />
        </>
      )}
      {name === "check" && <path d="m5 12 4.5 4.5L19 7" />}
      {name === "x" && (
        <>
          <path d="m6 6 12 12" />
          <path d="M18 6 6 18" />
        </>
      )}
      {name === "alert" && (
        <>
          <path d="M12 3 2.8 20h18.4L12 3Z" />
          <path d="M12 10v4.5" />
          <path d="M12 17.2v.2" />
        </>
      )}
    </svg>
  );
}

/* ------------------------------------------------------------------ */
/* Small UI primitives                                                 */
/* ------------------------------------------------------------------ */

function Skeleton({ className = "" }: { className?: string }) {
  return <div className={`animate-pulse rounded-xl bg-white/[0.045] ${className}`} />;
}

function SectionCard({
  index,
  title,
  subtitle,
  action,
  children,
  className = "",
}: {
  index: string;
  title: string;
  subtitle?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={`overflow-hidden rounded-3xl border border-white/10 bg-[#070912]/85 shadow-[0_24px_80px_rgba(0,0,0,0.35)] backdrop-blur-xl ${className}`}
    >
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-white/10 bg-gradient-to-r from-white/[0.045] via-transparent to-cyan-400/[0.05] px-5 py-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="font-mono text-[10px] font-bold tracking-[0.2em] text-cyan-300/80">
              {index}
            </span>
            <h2 className="text-sm font-bold text-[#F8FAFC] sm:text-base">{title}</h2>
          </div>
          {subtitle && <p className="mt-1 max-w-3xl text-[11px] leading-relaxed text-slate-400">{subtitle}</p>}
        </div>
        {action}
      </header>
      <div className="p-4 sm:p-5">{children}</div>
    </section>
  );
}

function Toggle({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  label: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
      className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-all duration-300 ease-out active:scale-[0.97] ${
        checked ? "bg-gradient-to-r from-cyan-400/80 to-fuchsia-400/80 shadow-[0_0_16px_rgba(0,240,255,0.35)]" : "bg-white/10"
      }`}
    >
      <span
        className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow transition-transform duration-300 ${
          checked ? "translate-x-[18px]" : "translate-x-[3px]"
        }`}
      />
    </button>
  );
}

function Modal({
  title,
  subtitle,
  onClose,
  children,
  footer,
  width = "max-w-3xl",
  disableTranslate = false,
}: {
  title: string;
  subtitle?: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  width?: string;
  /**
   * Opt-out terjemahan otomatis browser untuk dialog yang di-unmount secara
   * dinamis (insiden: Chrome Auto-Translate membungkus text node dalam <font>
   * sehingga React melempar NotFoundError saat dialog ditutup).
   */
  disableTranslate?: boolean;
}) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className={`fixed inset-0 z-[80] flex items-center justify-center bg-[#05050A]/85 p-3 backdrop-blur-xl sm:p-6${disableTranslate ? " notranslate" : ""}`}
      translate={disableTranslate ? "no" : undefined}
    >
      <div
        role="dialog"
        aria-modal="true"
        className={`flex max-h-[92vh] w-full ${width} flex-col overflow-hidden rounded-3xl border border-white/10 bg-[#070912] shadow-[0_0_140px_rgba(0,240,255,0.14)]`}
      >
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-white/10 bg-gradient-to-r from-cyan-400/[0.07] via-transparent to-fuchsia-400/[0.07] px-5 py-4">
          <div>
            <h3 className="text-sm font-bold text-[#F8FAFC] sm:text-base">{title}</h3>
            {subtitle && <p className="mt-1 text-[11px] leading-relaxed text-slate-400">{subtitle}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Tutup dialog"
            className="rounded-full border border-white/10 p-2 text-slate-400 transition hover:border-white/25 hover:bg-white/5 hover:text-white"
          >
            <Icon name="x" className="h-4 w-4" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto px-5 py-4">{children}</div>
        {footer && (
          <div className="flex flex-wrap justify-end gap-2 border-t border-white/10 bg-white/[0.015] px-5 py-3">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}

function ToastStack({ toasts, onDismiss }: { toasts: Toast[]; onDismiss: (id: number) => void }) {
  return (
    <div
      className="notranslate fixed bottom-4 right-4 z-[100] flex w-[min(22rem,calc(100vw-2rem))] flex-col gap-2"
      aria-live="polite"
      translate="no"
    >
      {toasts.map((toast) => {
        const styles =
          toast.kind === "success"
            ? "border-emerald-300/30 bg-emerald-400/10 text-emerald-50"
            : toast.kind === "error"
              ? "border-rose-300/30 bg-rose-400/10 text-rose-50"
              : "border-cyan-300/30 bg-cyan-400/10 text-cyan-50";
        const icon =
          toast.kind === "success" ? (
            <Icon name="check" className="mt-0.5 h-4 w-4 shrink-0 text-emerald-200" />
          ) : toast.kind === "error" ? (
            <Icon name="alert" className="mt-0.5 h-4 w-4 shrink-0 text-rose-200" />
          ) : (
            <Icon name="sparkles" className="mt-0.5 h-4 w-4 shrink-0 text-cyan-200" />
          );
        return (
          <div
            key={toast.id}
            className={`flex items-start gap-2 rounded-2xl border px-3 py-2.5 shadow-[0_0_30px_rgba(0,0,0,0.45)] backdrop-blur-xl ${styles}`}
          >
            {icon}
            <div className="min-w-0 flex-1">
              <p className="text-[12px] font-bold">{toast.title}</p>
              {toast.message && <p className="mt-0.5 text-[11px] leading-relaxed opacity-85">{toast.message}</p>}
            </div>
            <button
              type="button"
              onClick={() => onDismiss(toast.id)}
              aria-label="Tutup notifikasi"
              className="rounded-full p-1 opacity-70 transition hover:bg-white/10 hover:opacity-100"
            >
              <Icon name="x" className="h-3.5 w-3.5" />
            </button>
          </div>
        );
      })}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Data loading hook                                                   */
/* ------------------------------------------------------------------ */

function useReferenceConsole() {
  const [references, setReferences] = useState<AdminReference[]>([]);
  const [refsQuery, setRefsQuery] = useState<RefsQuery>(DEFAULT_REFS_QUERY);
  const [refsMeta, setRefsMeta] = useState<RefsMeta>(EMPTY_REFS_META);
  // Cermin ref agar loadReferences stabil (deps []) — tanpanya setiap fetch
  // membuat identitas baru dan mount effect me-loop tanpa henti.
  const refsQueryRef = useRef<RefsQuery>(DEFAULT_REFS_QUERY);
  const [taxonomy, setTaxonomy] = useState<TaxonomyData>({});
  const [jobs, setJobs] = useState<HarvestJob[]>([]);
  const [dataSource, setDataSource] = useState<"admin" | "public" | "none">("admin");
  const [loadingRefs, setLoadingRefs] = useState(true);
  const [loadingJobs, setLoadingJobs] = useState(true);
  const [taxonomyLoading, setTaxonomyLoading] = useState(true);
  const [refsError, setRefsError] = useState<string | null>(null);
  const [jobsError, setJobsError] = useState<string | null>(null);
  const [taxonomyError, setTaxonomyError] = useState<string | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const toastId = useRef(0);

  const pushToast = useCallback<ToastPush>((kind, title, message) => {
    const id = ++toastId.current;
    setToasts((prev) => [...prev, { id, kind, title, message }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((toast) => toast.id !== id));
    }, 5200);
  }, []);

  const dismissToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((toast) => toast.id !== id));
  }, []);

  const loadReferences = useCallback(async (
    overrides: Partial<RefsQuery> = {},
  ): Promise<{ meta: RefsMeta; itemCount: number }> => {
    const next: RefsQuery = { ...refsQueryRef.current, ...overrides };
    refsQueryRef.current = next;
    setRefsQuery(next);
    setLoadingRefs(true);
    try {
      const params = new URLSearchParams({
        page: String(next.page),
        limit: String(next.pageSize),
      });
      if (next.status !== "all") params.set("status", next.status);
      if (next.style) params.set("style", next.style);
      if (next.q) params.set("q", next.q);
      try {
        const envelope = await apiGet<AdminRefsEnvelope | RawReference[] | null>(
          `/admin/references?${params.toString()}`,
          { silent401: true },
        );
        const rows: RawReference[] = Array.isArray(envelope)
          ? envelope
          : Array.isArray(envelope?.items)
            ? envelope.items
            : [];
        const meta: RefsMeta = !envelope || Array.isArray(envelope)
          ? { ...EMPTY_REFS_META, total: rows.length, page_size: next.pageSize }
          : {
              total: envelope.total ?? rows.length,
              page: envelope.page ?? next.page,
              page_size: envelope.page_size ?? next.pageSize,
              total_pages: envelope.total_pages ?? 0,
              has_next: envelope.has_next ?? false,
              has_prev: envelope.has_prev ?? false,
              counts: envelope.counts ?? EMPTY_REFS_META.counts,
            };
        const items = rows.map(normalizeReference).filter((ref) => Boolean(ref.id));
        setReferences(items);
        setRefsMeta(meta);
        setDataSource("admin");
        setRefsError(null);
        return { meta, itemCount: items.length };
      } catch (err) {
        // Sesi kedaluwarsa: arahkan ke login, jangan tampilkan katalog publik
        // sekilas sebelum navigasi pergi.
        if (err instanceof ApiError && err.status === 401) {
          requireLogin(err);
          throw err;
        }
        // Fallback: katalog publik hanya berisi approved (satu halaman pageSize).
        const feed = await apiGet<RefFeed>(`/references?limit=${next.pageSize}&page=1`);
        const rows = Array.isArray(feed?.items) ? feed.items : [];
        const items = rows.map(normalizeReference).filter((ref) => Boolean(ref.id));
        const meta: RefsMeta = {
          ...EMPTY_REFS_META,
          total: feed?.total ?? items.length,
          page: 1,
          page_size: next.pageSize,
          total_pages: 1,
          counts: {
            all: items.length,
            pending: 0,
            approved: items.length,
            rejected: 0,
          },
        };
        refsQueryRef.current = { ...next, page: 1 };
        setRefsQuery({ ...next, page: 1 });
        setReferences(items);
        setRefsMeta(meta);
        setDataSource("public");
        setRefsError(null);
        return { meta, itemCount: items.length };
      }
    } catch (err) {
      setReferences([]);
      setRefsMeta(EMPTY_REFS_META);
      setDataSource("none");
      setRefsError(errorMessage(err));
      return { meta: EMPTY_REFS_META, itemCount: 0 };
    } finally {
      setLoadingRefs(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- stabil disengaja via refsQueryRef
  }, []);

  const loadJobs = useCallback(async () => {
    setLoadingJobs(true);
    try {
      const data = await apiGet<HarvestJob[] | null>("/admin/references/harvest-jobs");
      setJobs(Array.isArray(data) ? data : []);
      setJobsError(null);
    } catch (err) {
      setJobs([]);
      setJobsError(errorMessage(err));
    } finally {
      setLoadingJobs(false);
    }
  }, []);

  const loadTaxonomy = useCallback(async () => {
    setTaxonomyLoading(true);
    try {
      const data = await apiGet<TaxonomyData | null>("/taxonomy/reference-categories");
      setTaxonomy(data && typeof data === "object" ? data : {});
      setTaxonomyError(null);
    } catch (err) {
      setTaxonomy({});
      setTaxonomyError(errorMessage(err));
    } finally {
      setTaxonomyLoading(false);
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- pemuatan data awal saat mount
    void loadReferences();
    void loadJobs();
    void loadTaxonomy();
  }, [loadReferences, loadJobs, loadTaxonomy]);

  const setStatus = useCallback(
    async (ref: AdminReference, status: ReferenceStatus) => {
      try {
        await apiSend<AdminReference>("PATCH", `/admin/references/${ref.id}`, { status });
        // Status bisa memindahkan item keluar filter aktif → muat ulang halaman + total.
        await loadReferences();
        pushToast(
          "success",
          "Status diperbarui",
          `${ref.caption_text || "Referensi"} → ${STATUS_STYLES[status].label}`,
        );
      } catch (err) {
        pushToast("error", "Gagal memperbarui status", errorMessage(err));
      }
    },
    [pushToast, loadReferences],
  );

  const reclassify = useCallback(
    async (ref: AdminReference) => {
      try {
        const result = await apiPostJson<{ ok?: boolean; status?: string }>(
          `/admin/references/${ref.id}/reclassify`,
          {},
        );
        const nextStatus = result?.status === "rejected" || result?.status === "pending"
          ? result.status
          : "approved";
        await loadReferences();
        pushToast("success", "Re-classify dijalankan", `Status referensi → ${STATUS_STYLES[nextStatus].label}`);
      } catch (err) {
        pushToast("error", "Gagal re-classify", errorMessage(err));
      }
    },
    [pushToast, loadReferences],
  );

  const deleteReference = useCallback(
    /** Mengembalikan pesan error bila gagal (ditampilkan inline di dialog), null bila sukses. */
    async (ref: AdminReference): Promise<string | null> => {
      try {
        await apiDelete(`/admin/references/${ref.id}`);
        const { itemCount, meta } = await loadReferences();
        if (itemCount === 0 && meta.page > 1) {
          // Item terakhir di halaman final dihapus → mundur satu halaman.
          await loadReferences({ page: meta.page - 1 });
        }
        pushToast("success", "Referensi dihapus", ref.caption_text || "Item telah dihapus permanen.");
        return null;
      } catch (err) {
        return errorMessage(err);
      }
    },
    [pushToast, loadReferences],
  );

  const saveReference = useCallback(
    async (id: string, patch: ReferencePatch): Promise<SaveResult> => {
      try {
        const saved = await apiSend<AdminReference | null>("PATCH", `/admin/references/${id}`, patch);
        if (!saved) throw new Error("Respons kosong dari server");
        await loadReferences();
        return { ok: true };
      } catch (err) {
        return { ok: false, error: errorMessage(err) };
      }
    },
    [loadReferences],
  );

  const uploadFiles = useCallback(
    async (
      files: File[],
      autoApprove: boolean,
      onProgress: (progress: UploadProgress) => void,
      onResults?: (items: UploadResultItem[]) => void,
    ): Promise<void> => {
      const token = typeof window !== "undefined" ? localStorage.getItem("token") : null;
      let succeeded = 0;
      const failures: string[] = [];
      const results: UploadResultItem[] = [];

      for (const file of files) {
        try {
          await new Promise<void>((resolve, reject) => {
            const form = new FormData();
            form.append("file", file);
            // Field ini diterima backend; endpoint live menandai semua upload approved.
            form.append("auto_approve", String(autoApprove));

            const xhr = new XMLHttpRequest();
            xhr.open("POST", "/api/admin/references/upload");
            if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);
            xhr.upload.onprogress = (event) => {
              if (event.lengthComputable) {
                onProgress({
                  fileName: file.name,
                  sent: event.loaded,
                  total: event.total,
                  state: "uploading",
                });
              }
            };
            xhr.onload = () => {
              if (xhr.status >= 200 && xhr.status < 300) {
                try {
                  const body = JSON.parse(xhr.responseText) as { upload_results?: unknown };
                  const items: UploadResultItem[] = Array.isArray(body?.upload_results)
                    ? (body.upload_results as UploadResultItem[])
                    : [{ filename: file.name, status: "created" }];
                  results.push(...items.filter((item) => item.filename === file.name));
                } catch {
                  results.push({ filename: file.name, status: "created" });
                }
                resolve();
              } else {
                reject(new Error(parseUploadError(xhr.status, xhr.responseText)));
              }
            };
            xhr.onerror = () => reject(new Error("Koneksi gagal saat mengunggah gambar."));
            xhr.send(form);
          });
          succeeded += 1;
          onProgress({ fileName: file.name, sent: file.size, total: file.size, state: "done" });
        } catch (err) {
          failures.push(`${file.name}: ${errorMessage(err)}`);
          onProgress({ fileName: file.name, sent: 0, total: file.size, state: "error" });
        }
      }

      onResults?.(results);
      if (succeeded > 0) {
        // Upload baru muncul paling atas (created_at DESC) → kembali ke halaman 1.
        await loadReferences({ page: 1 });
      }
      if (failures.length > 0) {
        throw new Error(
          failures.length > 2
            ? `${failures.length} file gagal diunggah. Contoh: ${failures[0]}`
            : failures.join(" · "),
        );
      }
    },
    [loadReferences],
  );

  const hasActiveJob = jobs.some(isActiveJob);
  const previousJobs = useRef<HarvestJob[]>([]);

  // Poll 4 detik hanya bila ada job yang belum selesai.
  useEffect(() => {
    if (!hasActiveJob) return;
    const interval = window.setInterval(() => {
      void loadJobs();
    }, 4000);
    return () => window.clearInterval(interval);
  }, [hasActiveJob, loadJobs]);

  // Saat job running/queued selesai, segarkan grid agar baru tampil langsung.
  useEffect(() => {
    const previous = previousJobs.current;
    const wasActive = previous.some(isActiveJob);
    const nowActive = jobs.some(isActiveJob);
    if (wasActive && !nowActive) {
      void loadReferences();
    }
    previousJobs.current = jobs;
  }, [jobs, loadReferences]);

  return {
    references,
    refsQuery,
    refsMeta,
    taxonomy,
    jobs,
    dataSource,
    loadingRefs,
    loadingJobs,
    taxonomyLoading,
    refsError,
    jobsError,
    taxonomyError,
    toasts,
    pushToast,
    dismissToast,
    loadReferences,
    loadJobs,
    loadTaxonomy,
    setStatus,
    reclassify,
    deleteReference,
    saveReference,
    uploadFiles,
  };
}

function parseUploadError(status: number, body: string): string {
  try {
    const parsed = JSON.parse(body) as { detail?: unknown };
    if (typeof parsed?.detail === "string") return parsed.detail;
    if (Array.isArray(parsed?.detail)) {
      const first = parsed.detail[0] as { msg?: string } | undefined;
      if (first?.msg) return first.msg;
    }
  } catch {
    /* body bukan JSON */
  }
  return `Upload gagal (HTTP ${status})`;
}

/* ------------------------------------------------------------------ */
/* Harvest control deck                                                */
/* ------------------------------------------------------------------ */

type HarvestControlDeckProps = {
  taxonomy: TaxonomyData;
  busyMode: HarvestMode | null;
  onStartHarvest: (mode: "all-styles" | "keywords" | "urls", payload: Record<string, unknown>) => Promise<void>;
  onUploadFiles: (
    files: File[],
    options: { autoApprove: boolean },
    onProgress: (progress: UploadProgress) => void,
    onResults?: (items: UploadResultItem[]) => void,
  ) => Promise<void>;
};

function HarvestControlDeck({
  taxonomy,
  busyMode,
  onStartHarvest,
  onUploadFiles,
}: HarvestControlDeckProps) {
  const [maxPerStyle, setMaxPerStyle] = useState(4);
  const [autoApproveAll, setAutoApproveAll] = useState(true);

  const [keywordsText, setKeywordsText] = useState("");
  const [pickerCategory, setPickerCategory] = useState<"all" | HarvestKeywordCategoryId>("all");
  const [maxPerKeyword, setMaxPerKeyword] = useState(8);
  const [styleHint, setStyleHint] = useState("");
  const [autoApproveKeywords, setAutoApproveKeywords] = useState(true);
  const [keywordsError, setKeywordsError] = useState<string | null>(null);

  const [urlsText, setUrlsText] = useState("");
  const [autoApproveUrls, setAutoApproveUrls] = useState(true);
  const [urlsError, setUrlsError] = useState<string | null>(null);

  const [files, setFiles] = useState<File[]>([]);
  const [autoApproveUpload, setAutoApproveUpload] = useState(true);
  const [uploadProgress, setUploadProgress] = useState<UploadProgress[]>([]);
  const [uploadResults, setUploadResults] = useState<UploadResultItem[]>([]);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const styleOptions = taxonomy.style ?? [];

  const run = async (
    mode: HarvestMode,
    action: () => Promise<void>,
  ) => {
    if (busyMode) return;
    if (mode !== "upload") setUploadError(null);
    try {
      await action();
    } finally {
      if (mode === "upload") {
        window.setTimeout(() => setUploadProgress([]), 4000);
      }
    }
  };

  const handleAllStyles = async () => {
    if (maxPerStyle < 1) return;
    await run("all-styles", () =>
      onStartHarvest("all-styles", {
        max_per_style: maxPerStyle,
        auto_approve: autoApproveAll,
      }),
    );
  };

  const handleKeywords = async () => {
    const parsed = parseList(keywordsText);
    if (parsed.length === 0) {
      setKeywordsError("Masukkan minimal satu kata kunci.");
      return;
    }
    setKeywordsError(null);
    await run("keywords", () =>
      onStartHarvest("keywords", {
        keywords: parsed,
        max_per_keyword: maxPerKeyword,
        style_hint: styleHint || null,
        auto_approve: autoApproveKeywords,
      }),
    );
  };

  const toggleKeywordPill = (keyword: string) => {
    setKeywordsText((previous) => toggleKeyword(previous, keyword));
    setKeywordsError(null);
  };

  const clearKeywords = () => {
    setKeywordsText("");
    setKeywordsError(null);
  };

  const selectedKeywordCount = countKeywords(keywordsText);
  const activeKeywordsLower = useMemo(
    () => new Set(splitKeywords(keywordsText).map((keyword) => keyword.toLowerCase())),
    [keywordsText],
  );

  const handleUrls = async () => {
    const parsed = parseList(urlsText);
    if (parsed.length === 0) {
      setUrlsError("Tempel minimal satu URL gambar.");
      return;
    }
    const invalid = parsed.filter((url) => !/^https?:\/\//i.test(url));
    if (invalid.length > 0) {
      setUrlsError("Setiap URL harus diawali http:// atau https://.");
      return;
    }
    setUrlsError(null);
    await run("urls", () =>
      onStartHarvest("urls", { urls: parsed, auto_approve: autoApproveUrls }),
    );
  };

  const handleUpload = async () => {
    if (files.length === 0) {
      setUploadError("Pilih file gambar terlebih dahulu.");
      return;
    }
    const invalidType = files.filter((file) => !file.type.startsWith("image/"));
    if (invalidType.length > 0) {
      setUploadError("Semua file harus berupa gambar.");
      return;
    }
    const oversized = files.filter((file) => file.size > MAX_UPLOAD_BYTES);
    if (oversized.length > 0) {
      setUploadError("Maksimal 20 MB per file.");
      return;
    }

    setUploadError(null);
    setUploadResults([]);
    setUploadProgress(
      files.map((file) => ({
        fileName: file.name,
        sent: 0,
        total: file.size,
        state: "uploading",
      })),
    );

    await run("upload", async () => {
      await onUploadFiles(
        files,
        { autoApprove: autoApproveUpload },
        (progress) => {
          setUploadProgress((prev) =>
            prev.map((item) => (item.fileName === progress.fileName ? progress : item)),
          );
        },
        (items) => setUploadResults(items),
      );
    });
  };

  const busy = (mode: HarvestMode) => busyMode === mode;

  return (
    <div className="grid min-w-0 gap-4 lg:grid-cols-2">
      {/* 1. One-click all styles */}
      <div className="flex min-w-0 max-w-full flex-col rounded-2xl border border-white/10 bg-white/[0.025] p-4 transition-colors hover:border-cyan-300/25">
        <div className="flex items-start gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-cyan-400/20 to-blue-500/10 text-cyan-200 ring-1 ring-inset ring-cyan-300/25">
            <Icon name="layers" />
          </span>
          <div className="min-w-0">
            <h3 className="text-sm font-bold text-[#F8FAFC]">Panen Semua Style (1-Klik)</h3>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-400">
              Menarik referensi dari seluruh style taxonomy sekaligus dan mengusulkan kategori otomatis.
            </p>
            <span className="mt-1 inline-block"><BoothOnlyBadge /></span>
            <p className="mt-1 text-[10px] leading-relaxed text-slate-500">
              <span>Semua sudut kamera diterima; hanya non-booth pameran yang ditolak otomatis.</span>
            </p>
          </div>
        </div>

        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-wider text-slate-500">Max per style</span>
            <input
              type="number"
              min={1}
              max={50}
              value={maxPerStyle}
              onChange={(event) => setMaxPerStyle(Number(event.target.value) || 1)}
              className="w-full rounded-xl border border-white/10 bg-[#0B0E18] px-3 py-2 text-xs text-slate-100 outline-none transition focus:border-cyan-300/60"
            />
          </label>
          <div className="flex flex-col justify-between gap-2 rounded-xl border border-white/10 bg-white/[0.02] px-3 py-2">
            <span className="text-[10px] uppercase tracking-wider text-slate-500">Auto-approve</span>
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] text-slate-300">Langsung jadi Approved</span>
              <Toggle checked={autoApproveAll} onChange={setAutoApproveAll} label="Auto-approve semua style" />
            </div>
          </div>
        </div>

        <button
          type="button"
          onClick={() => void handleAllStyles()}
          disabled={busy("all-styles")}
          className="group mt-4 inline-flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-cyan-400/20 via-sky-500/20 to-fuchsia-400/20 px-4 py-2.5 text-[12px] font-bold text-white ring-1 ring-inset ring-cyan-300/40 transition-all duration-300 hover:shadow-[0_0_34px_rgba(0,240,255,0.22)] active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-50"
        >
          {busy("all-styles") ? <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-white/30 border-t-white" /> : <Icon name="sparkles" />}
          Panen Semua Style (1-Klik)
        </button>
      </div>

      {/* 2. Keyword harvester */}
      <div className="flex min-w-0 max-w-full flex-col rounded-2xl border border-white/10 bg-white/[0.025] p-4 transition-colors hover:border-fuchsia-300/25">
        <div className="flex items-start gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-fuchsia-400/20 to-violet-500/10 text-fuchsia-200 ring-1 ring-inset ring-fuchsia-300/25">
            <Icon name="tag" />
          </span>
          <div className="min-w-0">
            <h3 className="text-sm font-bold text-[#F8FAFC]">Custom Keyword Harvester</h3>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-400">
              Pisahkan koma atau baris baru. Tiap kata kunci diharpkan per style.
            </p>
            <span className="mt-1 inline-block"><BoothOnlyBadge /></span>
          </div>
        </div>

        <div className="mt-3">
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-wider text-slate-500">Kata kunci</span>
            <textarea
              value={keywordsText}
              onChange={(event) => setKeywordsText(event.target.value)}
              rows={2}
              placeholder="industrial_raw, minimalist_scandi, luxury_boutique"
              className="w-full resize-y rounded-xl border border-white/10 bg-[#0B0E18] px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600 outline-none transition focus:border-fuchsia-300/60"
            />
          </label>
        </div>

        {/* Kurasi kata kunci internasional: klik untuk tambah/hapus. */}
        <div className="notranslate mt-2" translate="no">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[10px] uppercase tracking-wider text-slate-500">
              <span>Kata Kunci Cepat (Klik untuk tambah)</span>
            </span>
            <span className="flex items-center gap-2">
              {selectedKeywordCount > 0 && (
                <span className="inline-flex items-center gap-1 rounded-full border border-fuchsia-300/30 bg-fuchsia-400/10 px-2 py-0.5 font-mono text-[9px] font-bold text-fuchsia-100">
                  <span>{selectedKeywordCount}</span>
                  <span>dipilih</span>
                </span>
              )}
              <button
                type="button"
                onClick={clearKeywords}
                disabled={selectedKeywordCount === 0}
                className="text-[10px] font-semibold text-slate-500 transition hover:text-fuchsia-200 disabled:cursor-not-allowed disabled:opacity-40"
              >
                <span>Bersihkan</span>
              </button>
            </span>
          </div>

          <div className="mt-1.5 flex max-w-full gap-1.5 overflow-x-auto pb-1" role="tablist" aria-label="Kategori kata kunci">
            <button
              type="button"
              role="tab"
              aria-selected={pickerCategory === "all"}
              onClick={() => setPickerCategory("all")}
              className={`shrink-0 rounded-full px-2.5 py-1 text-[10px] font-bold transition-all duration-300 active:scale-[0.98] ${
                pickerCategory === "all"
                  ? "bg-gradient-to-r from-fuchsia-400/25 via-pink-500/20 to-cyan-400/25 text-white ring-1 ring-inset ring-fuchsia-300/50"
                  : "border border-white/10 bg-white/[0.025] text-slate-400 hover:border-white/25 hover:text-slate-200"
              }`}
            >
              <span>Semua</span>
            </button>
            {HARVEST_KEYWORD_CATEGORIES.map((category) => {
              const active = pickerCategory === category.id;
              return (
                <button
                  key={category.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setPickerCategory(category.id)}
                  className={`shrink-0 rounded-full px-2.5 py-1 text-[10px] font-bold transition-all duration-300 active:scale-[0.98] ${
                    active
                      ? "bg-gradient-to-r from-fuchsia-400/25 via-pink-500/20 to-cyan-400/25 text-white ring-1 ring-inset ring-fuchsia-300/50"
                      : "border border-white/10 bg-white/[0.025] text-slate-400 hover:border-white/25 hover:text-slate-200"
                  }`}
                >
                  <span>{category.label}</span>
                </button>
              );
            })}
          </div>

          <div className="mt-1 max-h-40 overflow-y-auto rounded-xl border border-white/10 bg-white/[0.015] p-2">
            {(pickerCategory === "all" ? HARVEST_KEYWORD_CATEGORIES : HARVEST_KEYWORD_CATEGORIES.filter((category) => category.id === pickerCategory)).map(
              (category) => (
                <div key={category.id} className="mb-2 last:mb-0">
                  {pickerCategory === "all" && (
                    <p className="mb-1 px-0.5 text-[9px] font-bold uppercase tracking-wider text-slate-500">
                      <span>{category.label}</span>
                    </p>
                  )}
                  <div className="flex flex-wrap gap-1.5">
                    {category.keywords.map((keyword) => {
                      const active = activeKeywordsLower.has(keyword.toLowerCase());
                      return (
                        <button
                          key={keyword}
                          type="button"
                          aria-pressed={active}
                          onClick={() => toggleKeywordPill(keyword)}
                          className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-1 text-[10px] font-semibold transition-all duration-300 active:scale-[0.97] ${
                            active
                              ? "border-cyan-300/60 bg-cyan-400/15 text-cyan-50 shadow-[0_0_18px_rgba(0,240,255,0.25)]"
                              : "border-white/10 bg-white/[0.03] text-slate-300 hover:border-fuchsia-300/40 hover:text-fuchsia-50"
                          }`}
                        >
                          <span className={active ? "font-bold text-cyan-200" : "font-bold text-slate-600"}>
                            {active ? "✓" : "+"}
                          </span>
                          <span>{keyword}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ),
            )}
          </div>
        </div>

        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-wider text-slate-500">Max per keyword</span>
            <input
              type="number"
              min={1}
              max={100}
              value={maxPerKeyword}
              onChange={(event) => setMaxPerKeyword(Number(event.target.value) || 1)}
              className="w-full rounded-xl border border-white/10 bg-[#0B0E18] px-3 py-2 text-xs text-slate-100 outline-none transition focus:border-fuchsia-300/60"
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-wider text-slate-500">Style hint</span>
            <select
              value={styleHint}
              onChange={(event) => setStyleHint(event.target.value)}
              className="w-full truncate rounded-xl border border-white/10 bg-[#0B0E18] px-3 py-2 text-xs text-slate-100 outline-none transition focus:border-fuchsia-300/60"
            >
              <option value="">Tanpa hint</option>
              {styleOptions.map((item) => (
                <option key={item.slug} value={item.slug}>
                  {item.name_id}
                </option>
              ))}
            </select>
          </label>
        </div>

        <div className="mt-3 flex items-center justify-between gap-3 rounded-xl border border-white/10 bg-white/[0.02] px-3 py-2">
          <div className="flex items-center gap-2">
            <Icon name="sparkles" className="h-3.5 w-3.5 text-fuchsia-200/80" />
            <span className="text-[11px] text-slate-300">Auto-approve hasil</span>
          </div>
          <Toggle
            checked={autoApproveKeywords}
            onChange={setAutoApproveKeywords}
            label="Auto-approve hasil keyword"
          />
        </div>

        {keywordsError && <p className="mt-2 text-[11px] text-rose-300">{keywordsError}</p>}

        <button
          type="button"
          onClick={() => void handleKeywords()}
          disabled={busy("keywords")}
          className="mt-3 inline-flex w-full items-center justify-center gap-2 rounded-xl border border-fuchsia-300/30 bg-fuchsia-400/10 px-4 py-2.5 text-[12px] font-bold text-fuchsia-50 transition-all duration-300 hover:bg-fuchsia-400/20 hover:shadow-[0_0_30px_rgba(217,70,239,0.18)] active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-50"
        >
          {busy("keywords") ? <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-fuchsia-300/30 border-t-fuchsia-100" /> : <Icon name="sparkles" />}
          Panen Kata Kunci
        </button>
      </div>

      {/* 3. Batch URL ingest */}
      <div className="flex min-w-0 max-w-full flex-col rounded-2xl border border-white/10 bg-white/[0.025] p-4 transition-colors hover:border-cyan-300/25">
        <div className="flex items-start gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-cyan-400/20 to-sky-500/10 text-cyan-200 ring-1 ring-inset ring-cyan-300/25">
            <Icon name="link" />
          </span>
          <div className="min-w-0">
            <h3 className="text-sm font-bold text-[#F8FAFC]">Batch URL Ingest</h3>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-400">
              Tempel banyak URL gambar, satu per baris. Duplikat akan ditolak otomatis.
            </p>
            <span className="mt-1 inline-block"><BoothOnlyBadge /></span>
            <p className="mt-1 text-[10px] leading-relaxed text-slate-500">
              <span>URL non-booth pameran ditolak; alasan terlihat di Job Monitor.</span>
            </p>
          </div>
        </div>

        <label className="mt-3 flex flex-col gap-1">
          <span className="text-[10px] uppercase tracking-wider text-slate-500">URL gambar</span>
          <textarea
            value={urlsText}
            onChange={(event) => setUrlsText(event.target.value)}
            rows={3}
            placeholder={"https://contoh.com/booth-1.jpg\nhttps://contoh.com/booth-2.png"}
            className="w-full resize-y rounded-xl border border-white/10 bg-[#0B0E18] px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600 outline-none transition focus:border-cyan-300/60"
          />
        </label>

        <div className="mt-3 flex items-center justify-between gap-3 rounded-xl border border-white/10 bg-white/[0.02] px-3 py-2">
          <div className="flex items-center gap-2">
            <Icon name="link" className="h-3.5 w-3.5 text-cyan-200/80" />
            <span className="text-[11px] text-slate-300">Auto-approve hasil</span>
          </div>
          <Toggle checked={autoApproveUrls} onChange={setAutoApproveUrls} label="Auto-approve hasil ingest URL" />
        </div>

        {urlsError && <p className="mt-2 text-[11px] text-rose-300">{urlsError}</p>}

        <button
          type="button"
          onClick={() => void handleUrls()}
          disabled={busy("urls")}
          className="mt-3 inline-flex w-full items-center justify-center gap-2 rounded-xl border border-cyan-300/30 bg-cyan-400/10 px-4 py-2.5 text-[12px] font-bold text-cyan-50 transition-all duration-300 hover:bg-cyan-400/20 hover:shadow-[0_0_30px_rgba(0,240,255,0.18)] active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-50"
        >
          {busy("urls") ? <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-cyan-300/30 border-t-cyan-100" /> : <Icon name="link" />}
          Ingest URL
        </button>
      </div>

      {/* 4. Direct multi-file upload */}
      <div className="flex min-w-0 max-w-full flex-col rounded-2xl border border-white/10 bg-white/[0.025] p-4 transition-colors hover:border-fuchsia-300/25">
        <div className="flex items-start gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-fuchsia-400/20 to-violet-500/10 text-fuchsia-200 ring-1 ring-inset ring-fuchsia-300/25">
            <Icon name="upload" />
          </span>
          <div className="min-w-0">
            <h3 className="text-sm font-bold text-[#F8FAFC]">Direct Multi-File Upload</h3>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-400">
              Pilih beberapa gambar sekaligus. Proses per file dengan indikator progress.
            </p>
            <span className="mt-1 inline-block"><BoothOnlyBadge /></span>
            <p className="mt-1 text-[10px] leading-relaxed text-slate-500">
              <span>File booth pameran (sudut apa pun) diterima; non-booth ditolak dengan alasan.</span>
            </p>
          </div>
        </div>

        <label className="mt-3 flex cursor-pointer flex-col items-center justify-center gap-1 rounded-xl border border-dashed border-white/15 bg-white/[0.015] px-3 py-4 text-center transition hover:border-fuchsia-300/40 hover:bg-fuchsia-400/[0.04]">
          <Icon name="upload" className="h-5 w-5 text-fuchsia-200/80" />
          <span className="text-[11px] font-semibold text-slate-300">
            {files.length > 0 ? `${files.length} file terpilih` : "Pilih gambar"}
          </span>
          <span className="text-[10px] text-slate-500">PNG, JPG, WEBP · maks. 20 MB/file</span>
          <input
            type="file"
            accept="image/*"
            multiple
            className="sr-only"
            onChange={(event) => {
              setFiles(Array.from(event.target.files ?? []));
              setUploadError(null);
            }}
          />
        </label>

        {files.length > 0 && (
          <ul className="mt-2 max-h-24 space-y-1 overflow-y-auto">
            {files.map((file) => (
              <li key={`${file.name}-${file.size}`} className="flex items-center justify-between gap-2 rounded-lg bg-white/[0.03] px-2 py-1 text-[10px] text-slate-400">
                <span className="min-w-0 truncate">{file.name}</span>
                <span className="shrink-0 font-mono text-slate-500">{formatBytes(file.size)}</span>
              </li>
            ))}
          </ul>
        )}

        <div className="mt-3 flex items-center justify-between gap-3 rounded-xl border border-white/10 bg-white/[0.02] px-3 py-2">
          <div className="flex items-center gap-2">
            <Icon name="sparkles" className="h-3.5 w-3.5 text-fuchsia-200/80" />
            <span className="text-[11px] text-slate-300">Auto-approve hasil</span>
          </div>
          <Toggle
            checked={autoApproveUpload}
            onChange={setAutoApproveUpload}
            label="Auto-approve hasil upload"
          />
        </div>

        {uploadProgress.length > 0 && (
          <ul className="mt-3 space-y-2">
            {uploadProgress.map((item) => (
              <li key={item.fileName} className="space-y-1">
                <div className="flex items-center justify-between gap-2 text-[10px] text-slate-400">
                  <span className="min-w-0 truncate">{item.fileName}</span>
                  <span className="shrink-0 font-mono">
                    {item.state === "done"
                      ? "Selesai"
                      : item.state === "error"
                        ? "Gagal"
                        : `${Math.round(item.total > 0 ? (item.sent / item.total) * 100 : 0)}%`}
                  </span>
                </div>
                <div className="h-1.5 overflow-hidden rounded-full bg-white/10">
                  <div
                    className={`h-full rounded-full transition-all duration-300 ${
                      item.state === "error"
                        ? "bg-rose-400"
                        : item.state === "done"
                          ? "bg-emerald-400"
                          : "animate-neon-glow"
                    }`}
                    style={{
                      width: `${item.state === "uploading" && item.total > 0 ? Math.min(100, (item.sent / item.total) * 100) : item.state === "done" ? 100 : 8}%`,
                    }}
                  />
                </div>
              </li>
            ))}
          </ul>
        )}

        {uploadResults.length > 0 && (
          <ul className="mt-3 space-y-1 rounded-xl border border-white/10 bg-white/[0.02] px-3 py-2">
            {uploadResults.map((item, index) => (
              <li key={`${item.filename}-${index}`} className="text-[10px] leading-relaxed">
                <span
                  className={`font-bold ${
                    item.status === "created" || item.status === "duplicate"
                      ? "text-emerald-200"
                      : item.status === "pending_unverified" ||
                          item.status === "fail_open_approved"
                        ? "text-amber-200"
                        : "text-rose-200"
                  }`}
                >
                  <span>{item.filename}</span>
                  <span> — </span>
                  <span>
                    {item.status === "created"
                      ? "Diterima (terverifikasi Vision)"
                      : item.status === "duplicate"
                        ? "Duplikat"
                        : item.status === "rejected_non_booth"
                          ? "Ditolak (bukan booth pameran)"
                          : item.status === "pending_unverified"
                            ? "Pending — Vision tak terjangkau, perlu tinjauan"
                            : item.status === "fail_open_approved"
                              ? "Disetujui — Fail-Open (tanpa verifikasi Vision)"
                              : "Gagal"}
                  </span>
                </span>
                {item.reason && (
                  <span className="block text-slate-500">
                    <span>{item.reason}</span>
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}

        {uploadError && (
          <p className="mt-2 text-[11px] text-rose-300">
            <span>{uploadError}</span>
          </p>
        )}

        <button
          type="button"
          onClick={() => void handleUpload()}
          disabled={busy("upload") || files.length === 0}
          className="mt-3 inline-flex w-full items-center justify-center gap-2 rounded-xl border border-fuchsia-300/30 bg-fuchsia-400/10 px-4 py-2.5 text-[12px] font-bold text-fuchsia-50 transition-all duration-300 hover:bg-fuchsia-400/20 hover:shadow-[0_0_30px_rgba(217,70,239,0.18)] active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-50"
        >
          {busy("upload") ? <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-fuchsia-300/30 border-t-fuchsia-100" /> : <Icon name="upload" />}
          Upload Gambar
        </button>
      </div>
    </div>
  );
}

function parseList(value: string): string[] {
  return Array.from(
    new Set(
      value
        .split(/[\n,;]/)
        .map((item) => item.trim())
        .filter(Boolean),
    ),
  );
}

/* ------------------------------------------------------------------ */
/* Job monitor                                                         */
/* ------------------------------------------------------------------ */

type JobMonitorProps = {
  jobs: HarvestJob[];
  loading: boolean;
  error: string | null;
  hasActiveJob: boolean;
  onRefresh: () => void;
  refreshing: boolean;
  onCleanup: () => void;
  cleaning: boolean;
};

function JobMonitor({ jobs, loading, error, hasActiveJob, onRefresh, refreshing, onCleanup, cleaning }: JobMonitorProps) {
  const finishedCount = useMemo(
    () => jobs.filter((job) => job.status === "completed" || job.status === "failed").length,
    [jobs],
  );
  const sorted = useMemo(() => {
    return [...jobs].sort((a, b) => {
      const left = a.created_at ? new Date(a.created_at).getTime() : 0;
      const right = b.created_at ? new Date(b.created_at).getTime() : 0;
      return right - left;
    });
  }, [jobs]);

  return (
    <SectionCard
      index="02"
      title="Live Harvest Job Monitor"
      subtitle="Poll otomatis 4 detik hanya saat ada job queued/running. Grid moderasi menyegarkan sendiri saat job selesai."
      action={
        <div className="flex max-w-full flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-1 text-[10px] font-semibold ${
              hasActiveJob
                ? "border-cyan-300/30 bg-cyan-400/10 text-cyan-100"
                : "border-white/10 bg-white/[0.03] text-slate-400"
            }`}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${hasActiveJob ? "animate-pulse bg-cyan-300" : "bg-slate-500"}`} />
            <span>{hasActiveJob ? "Polling aktif" : "Polling berhenti"}</span>
          </span>
          <button
            type="button"
            onClick={onRefresh}
            disabled={refreshing}
            className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.03] px-3 py-1.5 text-[10px] font-semibold text-slate-300 transition hover:border-cyan-300/40 hover:text-white disabled:opacity-50"
          >
            <Icon name="refresh" className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </button>
          <button
            type="button"
            onClick={onCleanup}
            disabled={cleaning || finishedCount === 0}
            translate="no"
            className="notranslate inline-flex items-center gap-1.5 rounded-full border border-rose-300/25 bg-rose-400/[0.06] px-3 py-1.5 text-[10px] font-semibold text-rose-200 transition hover:bg-rose-400/15 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {cleaning ? (
              <span className="h-3 w-3 animate-spin rounded-full border-2 border-rose-300/30 border-t-rose-100" />
            ) : (
              <Icon name="trash" className="h-3.5 w-3.5" />
            )}
            <span>{cleaning ? "Menghapus…" : "Bersihkan Riwayat"}</span>
          </button>
        </div>
      }
    >
      {error && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-rose-300/25 bg-rose-400/10 px-4 py-3 text-[11px] text-rose-100">
          <span>Gagal memuat job harvest: {error}</span>
          <button type="button" onClick={onRefresh} className="font-semibold underline">
            Coba lagi
          </button>
        </div>
      )}

      {loading && jobs.length === 0 ? (
        <div className="space-y-2">
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-5/6" />
        </div>
      ) : sorted.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-2 rounded-2xl border border-dashed border-white/10 px-6 py-10 text-center">
          <div className="text-2xl text-slate-600">◇</div>
          <p className="text-xs font-semibold text-slate-300">Belum ada harvest job</p>
          <p className="max-w-sm text-[11px] leading-relaxed text-slate-500">
            Mulai satu dari empat mode ingesti di atas. Job akan muncul di sini dan otomatis dipantau.
          </p>
        </div>
      ) : (
        <div className="space-y-2">
          {sorted.map((job) => (
            <JobCard key={job.id} job={job} />
          ))}
        </div>
      )}
    </SectionCard>
  );
}

function JobCard({ job }: { job: HarvestJob }) {
  const status = JOB_STATUS_STYLES[job.status] ?? {
    badge: "border-slate-300/20 bg-slate-400/10 text-slate-200",
    dot: "bg-slate-400",
    label: job.status || "Unknown",
  };
  const counters: [string, string, number][] = [
    ["processed", "proc", job.processed_count ?? 0],
    ["approved", "appr", job.approved_count ?? 0],
    ["pending", "pend", job.pending_count ?? 0],
    ["rejected", "rej", job.rejected_count ?? 0],
    ["non-booth", "non-booth", job.rejected_non_booth ?? 0],
    ["gw-unavail", "gw-unavail", job.gateway_unavailable ?? 0],
    ["fail-open", "fail-open", job.fail_open_count ?? 0],
    ["duplicate", "dup", job.duplicate_count ?? 0],
    ["failed", "fail", job.failed_count ?? 0],
  ];

  return (
    <article className="rounded-2xl border border-white/10 bg-white/[0.025] p-3 transition-colors hover:border-white/20">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <p className="truncate text-[12px] font-bold text-[#F8FAFC]">
              {JOB_TYPE_LABELS[job.type] ?? job.type ?? "Harvest job"}
            </p>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[9px] font-bold ${status.badge}`}
            >
              <span className={`h-1.5 w-1.5 rounded-full ${status.dot} ${job.status === "running" ? "animate-ping" : ""}`} />
              {status.label}
            </span>
          </div>
          <p className="mt-1 font-mono text-[9px] text-slate-500">
            {formatDate(job.created_at)}
            {job.updated_at && job.updated_at !== job.created_at ? ` · diperbarui ${formatDate(job.updated_at)}` : ""}
          </p>
        </div>
        <div className="flex flex-wrap gap-1">
          {counters.map(([label, short, value]) => (
            <span
              key={label}
              className="rounded-md border border-white/10 bg-white/[0.03] px-1.5 py-1 font-mono text-[9px] text-slate-400"
              title={label}
            >
              <span className="text-slate-600">{short}</span>{" "}
              <span className="text-slate-200">{value}</span>
            </span>
          ))}
        </div>
      </div>

      {job.error_log && (
        <details className="mt-2 rounded-xl border border-rose-300/20 bg-rose-400/[0.06] px-3 py-2">
          <summary className="cursor-pointer text-[10px] font-semibold text-rose-200">
            Lihat log error ({job.error_log.split("\n").length} baris)
          </summary>
          <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap font-mono text-[10px] leading-relaxed text-rose-100/80">
            {job.error_log}
          </pre>
        </details>
      )}
    </article>
  );
}

/* ------------------------------------------------------------------ */
/* Moderation grid                                                     */
/* ------------------------------------------------------------------ */

type ModerationGridProps = {
  references: AdminReference[];
  query: RefsQuery;
  meta: RefsMeta;
  onQueryChange: (patch: Partial<RefsQuery>) => void;
  taxonomy: TaxonomyData;
  taxonomyLoading: boolean;
  taxonomyError: string | null;
  loading: boolean;
  error: string | null;
  dataSource: "admin" | "public" | "none";
  onRetry: () => void;
  onStatus: (ref: AdminReference, status: ReferenceStatus) => void;
  onReclassify: (ref: AdminReference) => void;
  onDelete: (ref: AdminReference) => void;
  onEdit: (ref: AdminReference) => void;
  busyId: string | null;
  busyAction: "approve" | "reject" | "reclassify" | null;
};

function ModerationGrid({
  references,
  query,
  meta,
  onQueryChange,
  taxonomy,
  taxonomyLoading,
  taxonomyError,
  loading,
  error,
  dataSource,
  onRetry,
  onStatus,
  onReclassify,
  onDelete,
  onEdit,
  busyId,
  busyAction,
}: ModerationGridProps) {
  const [queryInput, setQueryInput] = useState(query.q);
  const counts = meta.counts;
  const firstPageRender = useRef(true);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      const trimmed = queryInput.trim();
      if (trimmed !== query.q) onQueryChange({ q: trimmed, page: 1 });
    }, 250);
    return () => window.clearTimeout(timer);
  }, [queryInput, query.q, onQueryChange]);

  useEffect(() => {
    if (firstPageRender.current) {
      firstPageRender.current = false;
      return;
    }
    document
      .getElementById("moderation-grid")
      ?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [meta.page]);

  const resetFilters = () => {
    setQueryInput("");
    onQueryChange({ status: "all", style: "", q: "", page: 1 });
  };

  const rangeStart = meta.total === 0 ? 0 : (meta.page - 1) * meta.page_size + 1;
  const rangeEnd = Math.min(meta.page * meta.page_size, meta.total);

  return (
    <div id="moderation-grid" className="scroll-mt-24">
    <SectionCard
      index="03"
      title="Moderation Grid & Style DNA"
      subtitle="Filter status, gaya, dan teks. Aktifkan re-classify AI atau edit blueprint per referensi."
      action={
        <div className="flex items-center gap-2">
          <span
            className="notranslate rounded-full border border-white/10 bg-white/[0.03] px-2.5 py-1 font-mono text-[10px] text-slate-400"
            translate="no"
          >
            <span>{references.length}</span>
            <span> / </span>
            <span>{meta.total}</span>
          </span>
        </div>
      }
    >
      {dataSource === "public" && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-amber-300/25 bg-amber-400/10 px-4 py-2.5 text-[11px] text-amber-100">
          <span>
            Sumber data: katalog publik (approved saja) — endpoint admin belum merespons. Perubahan tetap
            dikirim ke endpoint admin.
          </span>
          <button type="button" onClick={onRetry} className="font-semibold underline">
            Coba admin
          </button>
        </div>
      )}

      <div className="mb-4 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap gap-1.5">
          {STATUS_FILTERS.map((filter) => {
            const active = query.status === filter.key;
            const count = counts[filter.key] ?? 0;
            return (
              <button
                key={filter.key}
                type="button"
                onClick={() => onQueryChange({ status: filter.key, page: 1 })}
                aria-pressed={active}
                className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-[11px] font-semibold transition-all duration-300 active:scale-[0.98] ${
                  active
                    ? "bg-gradient-to-r from-cyan-400/20 via-sky-500/20 to-fuchsia-400/20 text-white ring-1 ring-inset ring-cyan-300/50 shadow-[0_0_24px_rgba(0,240,255,0.16)]"
                    : "border border-white/10 bg-white/[0.025] text-slate-400 hover:border-white/25 hover:text-slate-200"
                }`}
              >
                {filter.label}
                <span className={`font-mono text-[10px] ${active ? "text-cyan-100" : "text-slate-500"}`}>
                  {count}
                </span>
              </button>
            );
          })}
        </div>

        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <select
            value={query.style}
            onChange={(event) => onQueryChange({ style: event.target.value, page: 1 })}
            aria-label="Filter style"
            className="w-full truncate rounded-xl border border-white/10 bg-[#0B0E18] px-3 py-2 text-[11px] text-slate-100 outline-none transition focus:border-cyan-300/60 sm:w-56"
          >
            <option value="">
              {taxonomyLoading ? "Memuat taksonomi…" : "Semua style"}
            </option>
            {(taxonomy.style ?? []).map((item) => (
              <option key={item.slug} value={item.slug}>
                {item.name_id}
              </option>
            ))}
          </select>
          <div className="relative flex-1 sm:min-w-[15rem]">
            <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-xs text-slate-500">
              ⌕
            </span>
            <input
              type="text"
              value={queryInput}
              onChange={(event) => setQueryInput(event.target.value)}
              placeholder="Cari caption, blueprint, tag…"
              className="w-full rounded-xl border border-white/10 bg-[#0B0E18] py-2 pl-9 pr-3 text-[11px] text-slate-100 placeholder:text-slate-600 outline-none transition focus:border-cyan-300/60"
            />
          </div>
        </div>
      </div>

      {taxonomyError && (
        <p className="mb-3 text-[11px] text-amber-300">
          Taksonomi gagal dimuat: {taxonomyError} — filter style tidak tersedia.
        </p>
      )}

      {loading ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {Array.from({ length: 8 }).map((_, index) => (
            <div key={index} className="overflow-hidden rounded-2xl border border-white/10 bg-white/[0.02]">
              <Skeleton className="aspect-[4/3] rounded-none" />
              <div className="space-y-2 p-3">
                <Skeleton className="h-3 w-1/3" />
                <Skeleton className="h-3 w-full" />
                <Skeleton className="h-3 w-2/3" />
              </div>
            </div>
          ))}
        </div>
      ) : error ? (
        <div className="flex flex-col items-center gap-3 rounded-2xl border border-rose-300/25 bg-rose-400/10 px-6 py-14 text-center">
          <Icon name="alert" className="h-6 w-6 text-rose-200" />
          <p className="text-sm text-rose-100">{error}</p>
          <button
            type="button"
            onClick={onRetry}
            className="rounded-full border border-rose-300/30 px-4 py-1.5 text-[11px] font-semibold text-rose-50 transition hover:bg-rose-400/10"
          >
            Coba lagi
          </button>
        </div>
      ) : references.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-2 rounded-2xl border border-dashed border-white/10 px-6 py-14 text-center">
          <div className="text-3xl text-slate-600">◇</div>
          <p className="text-sm font-semibold text-slate-200">Tidak ada referensi dengan filter ini</p>
          <p className="max-w-sm text-[11px] leading-relaxed text-slate-500">
            {meta.total === 0
              ? "Galeri masih kosong. Mulai panen dari control deck di atas."
              : "Coba longgarkan filter atau reset untuk melihat seluruh koleksi."}
          </p>
          {meta.total > 0 && (
            <button
              type="button"
              onClick={resetFilters}
              className="mt-2 rounded-full border border-cyan-300/30 px-4 py-1.5 text-[11px] font-semibold text-cyan-100 transition hover:bg-cyan-400/10"
            >
              Reset Filter
            </button>
          )}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {references.map((ref) => (
              <ReferenceCard
                key={ref.id}
                item={ref}
                taxonomy={taxonomy}
                busy={busyId === ref.id}
                busyAction={busyId === ref.id ? busyAction : null}
                onStatus={onStatus}
                onReclassify={onReclassify}
                onDelete={onDelete}
                onEdit={onEdit}
              />
            ))}
          </div>
          <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-white/10 pt-3 text-[10px] text-slate-500">
            <span className="notranslate" translate="no">
              <span>Menampilkan </span>
              {meta.total === 0 ? (
                <span>0 dari 0 referensi</span>
              ) : (
                <>
                  <span>{rangeStart}</span>
                  <span>–</span>
                  <span>{rangeEnd}</span>
                  <span> dari </span>
                  <span>{meta.total}</span>
                  <span> referensi</span>
                </>
              )}
            </span>
            <span className="font-mono uppercase tracking-wider text-slate-600">Material You · Neon</span>
          </div>
          {meta.total_pages > 1 && (
            <div className="mt-3 flex flex-wrap items-center justify-center gap-2">
              <button
                type="button"
                disabled={!meta.has_prev || loading}
                onClick={() => onQueryChange({ page: meta.page - 1 })}
                className="rounded-full border border-white/10 bg-white/[0.03] px-4 py-1.5 text-[11px] font-semibold text-slate-200 transition hover:border-cyan-300/40 disabled:cursor-not-allowed disabled:opacity-40"
              >
                Sebelumnya
              </button>
              <span className="notranslate font-mono text-[10px] text-slate-400" translate="no">
                <span>Halaman </span>
                <span>{meta.page}</span>
                <span> dari </span>
                <span>{meta.total_pages}</span>
              </span>
              <button
                type="button"
                disabled={!meta.has_next || loading}
                onClick={() => onQueryChange({ page: meta.page + 1 })}
                className="rounded-full border border-white/10 bg-white/[0.03] px-4 py-1.5 text-[11px] font-semibold text-slate-200 transition hover:border-cyan-300/40 disabled:cursor-not-allowed disabled:opacity-40"
              >
                Berikutnya
              </button>
              <select
                value={query.pageSize}
                onChange={(event) =>
                  onQueryChange({ pageSize: Number(event.target.value) || 24, page: 1 })
                }
                aria-label="Jumlah per halaman"
                className="rounded-full border border-white/10 bg-[#0B0E18] px-3 py-1.5 text-[11px] text-slate-200 outline-none transition focus:border-cyan-300/60"
              >
                {PAGE_SIZE_OPTIONS.map((size) => (
                  <option key={size} value={size}>
                    {size} / halaman
                  </option>
                ))}
              </select>
            </div>
          )}
        </>
      )}
    </SectionCard>
    </div>
  );
}

type ReferenceCardProps = {
  item: AdminReference;
  taxonomy: TaxonomyData;
  busy: boolean;
  busyAction: "approve" | "reject" | "reclassify" | null;
  onStatus: (ref: AdminReference, status: ReferenceStatus) => void;
  onReclassify: (ref: AdminReference) => void;
  onDelete: (ref: AdminReference) => void;
  onEdit: (ref: AdminReference) => void;
};

function ReferenceCard({
  item,
  taxonomy,
  busy,
  busyAction,
  onStatus,
  onReclassify,
  onDelete,
  onEdit,
}: ReferenceCardProps) {
  const status = STATUS_STYLES[item.status];
  const categories = referenceCategories(item, taxonomy).slice(0, 3);
  const hiddenCategories = Math.max(0, referenceCategories(item, taxonomy).length - categories.length);
  const imageUrl = item.thumbnail_url || item.image_url;
  const quality =
    item.quality_score === null || item.quality_score === undefined
      ? null
      : Math.max(0, Math.min(100, item.quality_score));

  return (
    <article
      className="notranslate group flex flex-col overflow-hidden rounded-2xl border border-white/10 bg-white/[0.025] transition-all duration-300 hover:-translate-y-0.5 hover:border-cyan-300/40 hover:shadow-[0_0_34px_rgba(0,240,255,0.12)]"
      translate="no"
    >
      <div className="relative aspect-[4/3] overflow-hidden bg-slate-900">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={imageUrl}
          alt={item.caption_text || "Referensi"}
          loading="lazy"
          decoding="async"
          className="h-full w-full object-cover transition duration-500 group-hover:scale-105"
          onError={(event) => {
            const target = event.currentTarget;
            if (target.dataset.fallback !== "1") {
              target.dataset.fallback = "1";
              target.src =
                "data:image/svg+xml;utf8," +
                encodeURIComponent(
                  '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480" viewBox="0 0 640 480"><rect width="640" height="480" fill="#0B0E18"/><path d="M120 340 240 190l90 110 60-70 130 170H120Z" fill="none" stroke="#1E293B" stroke-width="12"/><circle cx="250" cy="170" r="28" fill="#1E293B"/></svg>',
                );
            }
          }}
        />
        <div className="absolute inset-0 bg-gradient-to-t from-[#05050A]/90 via-transparent to-transparent" />
        <div className="absolute left-2 top-2 flex flex-wrap items-center gap-1">
          <span className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[9px] font-bold ${status.badge}`}>
            <span className={`h-1.5 w-1.5 rounded-full ${status.dot}`} />
            {status.label}
          </span>
          {quality !== null && (
            <span className="rounded-full border border-white/15 bg-[#05050A]/80 px-2 py-0.5 font-mono text-[9px] font-bold text-slate-200">
              SKOR {Math.round(quality)}
            </span>
          )}
        </div>
        {item.lighting_profile && (
          <span className="absolute bottom-2 left-2 max-w-[70%] truncate rounded-full border border-white/10 bg-[#05050A]/80 px-2 py-0.5 text-[9px] text-slate-300">
            {item.lighting_profile}
          </span>
        )}
      </div>

      <div className="flex flex-1 flex-col gap-2 p-3">
        <p className="line-clamp-2 text-[12px] font-semibold leading-relaxed text-[#F8FAFC]">
          {item.caption_text || "Tanpa judul"}
        </p>

        <div className="flex flex-wrap gap-1">
          {categories.length === 0 ? (
            <span className="rounded-full border border-white/10 px-2 py-0.5 text-[9px] text-slate-500">
              Tanpa kategori
            </span>
          ) : (
            categories.map((category) => (
              <span
                key={`${category.dimension}-${category.slug}`}
                title={`${category.dimension === "unassigned" ? "Kategori" : DIMENSION_LABELS[category.dimension]} · ${category.slug}`}
                className="max-w-[10rem] truncate rounded-full border border-cyan-300/20 bg-cyan-400/10 px-2 py-0.5 text-[9px] text-cyan-100"
              >
                {category.name_id}
              </span>
            ))
          )}
          {hiddenCategories > 0 && (
            <span
              title={referenceCategories(item, taxonomy)
                .slice(3)
                .map((category) => `${category.name_id} (${category.slug})`)
                .join(" · ")}
              className="rounded-full border border-white/10 px-2 py-0.5 text-[9px] text-slate-500"
            >
              +{hiddenCategories}
            </span>
          )}
        </div>

        <p className="line-clamp-3 flex-1 text-[10px] leading-relaxed text-slate-500">
          {item.prompt_blueprint || "Belum ada prompt blueprint / Style DNA."}
        </p>

        <div className="mt-auto flex flex-wrap items-center gap-1 pt-1">
          <button
            type="button"
            onClick={() => onStatus(item, "approved")}
            disabled={busy}
            className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg border border-emerald-300/25 bg-emerald-400/10 px-2 py-1.5 text-[10px] font-bold text-emerald-100 transition hover:bg-emerald-400/20 disabled:opacity-40"
          >
            {busy && busyAction === "approve" ? <span className="h-3 w-3 animate-spin rounded-full border-2 border-emerald-300/30 border-t-emerald-100" /> : <Icon name="check" className="h-3 w-3" />}
            <span>Approve</span>
          </button>
          <button
            type="button"
            onClick={() => onStatus(item, "rejected")}
            disabled={busy}
            className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg border-rose-300/20 bg-rose-400/10 px-2 py-1.5 text-[10px] font-bold text-rose-100 transition hover:bg-rose-400/20 disabled:opacity-40"
          >
            {busy && busyAction === "reject" ? <span className="h-3 w-3 animate-spin rounded-full border-2 border-rose-300/30 border-t-rose-100" /> : <Icon name="x" className="h-3 w-3" />}
            <span>Reject</span>
          </button>
          <button
            type="button"
            onClick={() => onReclassify(item)}
            disabled={busy}
            title="Re-classify AI"
            className="inline-flex items-center justify-center gap-1 rounded-lg border border-fuchsia-300/25 bg-fuchsia-400/10 px-2 py-1.5 text-[10px] font-bold text-fuchsia-100 transition hover:bg-fuchsia-400/20 disabled:opacity-40"
          >
            {busy && busyAction === "reclassify" ? <span className="h-3 w-3 animate-spin rounded-full border-2 border-fuchsia-300/30 border-t-fuchsia-100" /> : <Icon name="sparkles" className="h-3 w-3" />}
            <span className="hidden sm:inline">Re-Classify</span>
          </button>
          <button
            type="button"
            onClick={() => onEdit(item)}
            title="Edit referensi"
            aria-label="Edit referensi"
            className="rounded-lg border border-white/10 bg-white/[0.03] p-1.5 text-slate-300 transition hover:border-cyan-300/40 hover:text-white disabled:opacity-40"
            disabled={busy}
          >
            <Icon name="edit" className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => onDelete(item)}
            title="Hapus referensi"
            aria-label="Hapus referensi"
            className="rounded-lg border border-rose-300/20 bg-rose-400/5 p-1.5 text-rose-200 transition hover:bg-rose-400/20 disabled:opacity-40"
            disabled={busy}
          >
            <Icon name="trash" className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </article>
  );
}

/* ------------------------------------------------------------------ */
/* Edit modal                                                          */
/* ------------------------------------------------------------------ */

function EditReferenceModal({
  reference,
  taxonomy,
  onClose,
  onSave,
}: {
  reference: AdminReference;
  taxonomy: TaxonomyData;
  onClose: () => void;
  onSave: (patch: ReferencePatch) => Promise<SaveResult>;
}) {
  const [title, setTitle] = useState(reference.caption_text ?? "");
  const [status, setStatus] = useState<ReferenceStatus>(reference.status);
  const [lighting, setLighting] = useState(reference.lighting_profile ?? "");
  const [prompt, setPrompt] = useState(reference.prompt_blueprint ?? "");
  const [selected, setSelected] = useState<string[]>(() =>
    Array.from(
      new Set(
        [
          ...reference.category_slugs,
          ...(reference.category_slug ? [reference.category_slug] : []),
        ].filter(Boolean),
      ),
    ),
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [openDims, setOpenDims] = useState<Record<Dimension, boolean>>({
    style: true,
    layout: true,
    structure: true,
    industry: true,
    size: true,
  });

  const allSlugs = Array.from(new Set(selected.filter(Boolean)));
  const unassigned = allSlugs.filter(
    (slug) => !DIMENSIONS.some((dimension) => (taxonomy[dimension] ?? []).some((item) => item.slug === slug)),
  );

  const toggleSlug = (slug: string) => {
    setSelected((prev) => (prev.includes(slug) ? prev.filter((item) => item !== slug) : [...prev, slug]));
  };

  const lightingOptions = useMemo(() => {
    const presets: { value: string; label: string }[] = LIGHTING_PRESETS.map((preset) => ({ value: preset.value, label: preset.label }));
    const current = lighting;
    const known = presets.some((preset) => preset.value === current);
    if (current && !known) presets.unshift({ value: current, label: current });
    return presets;
  }, [lighting]);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSaving(true);
    setError(null);
    const result = await onSave({
      caption_text: title.trim() || null,
      status,
      lighting_profile: lighting || null,
      prompt_blueprint: prompt.trim() || null,
      category_slugs: JSON.stringify(allSlugs),
    });
    setSaving(false);
    if (!result.ok) {
      setError(result.error);
      return;
    }
    onClose();
  };

  return (
    <Modal
      title="Edit Referensi"
      subtitle="Perbarui judul, status, lighting, Style DNA, dan peta kategori multi-dimensi."
      onClose={onClose}
      width="max-w-4xl"
      footer={
        <>
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="rounded-full border border-white/10 bg-white/[0.03] px-4 py-2 text-[11px] font-semibold text-slate-300 transition hover:border-white/25 hover:text-white disabled:opacity-50"
          >
            Batal
          </button>
          <button
            type="submit"
            form="reference-edit-form"
            disabled={saving}
            className="inline-flex items-center gap-2 rounded-full bg-gradient-to-r from-cyan-400/20 via-sky-500/20 to-fuchsia-400/20 px-4 py-2 text-[11px] font-bold text-white ring-1 ring-inset ring-cyan-300/40 transition hover:shadow-[0_0_30px_rgba(0,240,255,0.22)] disabled:opacity-50"
          >
            {saving ? <span className="h-3 w-3 animate-spin rounded-full border-2 border-white/30 border-t-white" /> : <Icon name="check" className="h-3.5 w-3.5" />}
            Simpan Perubahan
          </button>
        </>
      }
    >
      <form id="reference-edit-form" onSubmit={handleSubmit} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-wider text-slate-500">Judul / caption</span>
            <input
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="Nama referensi"
              className="w-full rounded-xl border border-white/10 bg-[#0B0E18] px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600 outline-none transition focus:border-cyan-300/60"
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-wider text-slate-500">Status</span>
            <select
              value={status}
              onChange={(event) => setStatus(event.target.value as ReferenceStatus)}
              className="w-full rounded-xl border border-white/10 bg-[#0B0E18] px-3 py-2 text-xs text-slate-100 outline-none transition focus:border-cyan-300/60"
            >
              <option value="pending">Pending</option>
              <option value="approved">Approved</option>
              <option value="rejected">Rejected</option>
            </select>
          </label>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1">
            <span className="text-[10px] uppercase tracking-wider text-slate-500">Lighting profile</span>
            <select
              value={lighting}
              onChange={(event) => setLighting(event.target.value)}
              className="w-full truncate rounded-xl border border-white/10 bg-[#0B0E18] px-3 py-2 text-xs text-slate-100 outline-none transition focus:border-cyan-300/60"
            >
              <option value="">Tanpa profile</option>
              {lightingOptions.map((option) => (
                <option key={option.value || "none"} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <div className="rounded-xl border border-white/10 bg-white/[0.02] px-3 py-2">
            <p className="text-[10px] uppercase tracking-wider text-slate-500">Kategori terpilih</p>
            <p className="mt-1 text-[11px] font-semibold text-slate-300">{allSlugs.length} slug</p>
          </div>
        </div>

        <label className="flex flex-col gap-1">
          <span className="text-[10px] uppercase tracking-wider text-slate-500">Style DNA / Prompt Blueprint</span>
          <textarea
            value={prompt}
            onChange={(event) => setPrompt(event.target.value)}
            rows={5}
            placeholder="Deskripsi prompt, komposisi, lighting, material, dan gaya visual…"
            className="w-full resize-y rounded-xl border border-white/10 bg-[#0B0E18] px-3 py-2 text-xs leading-relaxed text-slate-100 placeholder:text-slate-600 outline-none transition focus:border-cyan-300/60"
          />
        </label>

        <div className="rounded-2xl border border-white/10 bg-white/[0.02]">
          <div className="flex items-center justify-between border-b border-white/10 px-4 py-3">
            <div>
              <p className="text-[11px] font-bold text-[#F8FAFC]">Peta Kategori Multi-Dimensi</p>
              <p className="text-[10px] text-slate-500">Semua slug dikirim sebagai category_slugs (JSON).</p>
            </div>
            <span className="font-mono text-[10px] text-cyan-200">{allSlugs.length} dipilih</span>
          </div>

          <div className="max-h-[20rem] overflow-y-auto p-3">
            {DIMENSIONS.map((dimension) => {
              const items = taxonomy[dimension] ?? [];
              const selectedInDim = allSlugs.filter((slug) =>
                items.some((item) => item.slug === slug),
              ).length;
              const open = openDims[dimension];
              return (
                <div key={dimension} className="mb-2 last:mb-0">
                  <button
                    type="button"
                    onClick={() => setOpenDims((prev) => ({ ...prev, [dimension]: !prev[dimension] }))}
                    aria-expanded={open}
                    className="flex w-full items-center justify-between rounded-lg px-2 py-1.5 text-[11px] font-bold text-slate-300 transition hover:bg-white/[0.04]"
                  >
                    <span>{DIMENSION_LABELS[dimension]}</span>
                    <span className="flex items-center gap-2 font-mono text-[10px] text-slate-500">
                      {selectedInDim} pilihan
                      <span className={`transition-transform ${open ? "rotate-90" : ""}`}>›</span>
                    </span>
                  </button>
                  {open && (
                    <div className="grid grid-cols-1 gap-1 px-1 pb-2 sm:grid-cols-2">
                      {items.length === 0 && (
                        <p className="px-2 py-1 text-[10px] text-slate-600">Belum ada kategori.</p>
                      )}
                      {items.map((item) => (
                        <label
                          key={item.slug}
                          className="flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-[11px] text-slate-300 transition hover:bg-white/[0.035]"
                        >
                          <input
                            type="checkbox"
                            checked={allSlugs.includes(item.slug)}
                            onChange={() => toggleSlug(item.slug)}
                            className="h-3.5 w-3.5 shrink-0 accent-cyan-300"
                          />
                          <span className="min-w-0 truncate">{item.name_id}</span>
                        </label>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}

            {unassigned.length > 0 && (
              <div className="mt-2 rounded-xl border border-amber-300/20 bg-amber-400/10 p-2">
                <p className="mb-1 text-[10px] font-bold text-amber-200">Slug legasi / tak terklasifikasi</p>
                <div className="flex flex-wrap gap-1">
                  {unassigned.map((slug) => (
                    <button
                      key={slug}
                      type="button"
                      onClick={() => toggleSlug(slug)}
                      aria-pressed={allSlugs.includes(slug)}
                      className={`rounded-full border px-2 py-0.5 text-[10px] ${
                        allSlugs.includes(slug)
                          ? "border-amber-200/40 bg-amber-300/20 text-amber-50"
                          : "border-white/10 text-slate-400"
                      }`}
                    >
                      {slug}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>

        {error && (
          <div className="rounded-2xl border border-rose-300/30 bg-rose-400/10 px-3 py-2 text-[11px] text-rose-100">
            {error}
          </div>
        )}
      </form>
    </Modal>
  );
}

/* ------------------------------------------------------------------ */
/* Delete confirmation                                                 */
/* ------------------------------------------------------------------ */

function DeleteConfirmDialog({
  reference,
  onClose,
  onConfirm,
  busy,
  error,
}: {
  reference: AdminReference | null;
  onClose: () => void;
  onConfirm: () => void;
  busy: boolean;
  error: string | null;
}) {
  if (!reference) return null;
  return (
    <Modal
      title="Hapus Referensi?"
      subtitle="Tindakan ini permanen dan tidak dapat dikembalikan."
      onClose={onClose}
      width="max-w-md"
      disableTranslate
      footer={
        <>
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="rounded-full border border-white/10 bg-white/[0.03] px-4 py-2 text-[11px] font-semibold text-slate-300 transition hover:border-white/25 hover:text-white disabled:opacity-50"
          >
            <span>Batal</span>
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={busy}
            className="inline-flex items-center gap-2 rounded-full bg-rose-400/15 px-4 py-2 text-[11px] font-bold text-rose-50 ring-1 ring-inset ring-rose-300/40 transition hover:bg-rose-400/25 disabled:opacity-50"
          >
            {busy ? <span className="h-3 w-3 animate-spin rounded-full border-2 border-rose-300/30 border-t-rose-100" /> : <Icon name="trash" className="h-3.5 w-3.5" />}
            <span>{busy ? "Menghapus…" : "Hapus Permanen"}</span>
          </button>
        </>
      }
    >
      {error && (
        <div className="mb-3 rounded-2xl border border-rose-300/30 bg-rose-400/10 px-3 py-2 text-[11px] leading-relaxed text-rose-100">
          <span>Gagal menghapus: {error}</span>
        </div>
      )}
      <div className="flex items-start gap-3">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={reference.thumbnail_url || reference.image_url}
          alt=""
          loading="lazy"
          decoding="async"
          className="h-16 w-20 shrink-0 rounded-xl border border-white/10 object-cover"
        />
        <div className="min-w-0">
          <p className="text-[12px] font-semibold leading-relaxed text-[#F8FAFC]">
            {reference.caption_text || "Tanpa judul"}
          </p>
          <p className="mt-1 font-mono text-[9px] text-slate-500">{reference.id}</p>
          <p className="mt-2 text-[11px] leading-relaxed text-slate-400">
            Semua kategori, metadata, dan referensi gambar akan dihapus permanen dari koleksi admin.
          </p>
        </div>
      </div>
    </Modal>
  );
}

/* ------------------------------------------------------------------ */
/* Panel                                                               */
/* ------------------------------------------------------------------ */

/** Menangkap error render di panel ini agar tidak memutihkan seluruh /admin. */
class PanelErrorBoundary extends Component<{ children: ReactNode }, { error: string | null }> {
  state = { error: null as string | null };

  static getDerivedStateFromError(err: unknown): { error: string } {
    return { error: errorMessage(err) };
  }

  componentDidCatch(err: unknown): void {
    console.error("ReferenceHarvesterPanel crash tertangkap:", err);
  }

  render(): ReactNode {
    if (this.state.error) {
      return (
        <div className="rounded-3xl border border-rose-300/25 bg-rose-400/10 px-5 py-8 text-center">
          <p className="text-sm font-bold text-rose-100">Galeri Referensi gagal dimuat</p>
          <p className="mx-auto mt-1 max-w-md text-[11px] leading-relaxed text-rose-100/80">
            {this.state.error}
          </p>
          <button
            type="button"
            onClick={() => this.setState({ error: null })}
            className="mt-3 rounded-full border border-rose-300/30 px-4 py-1.5 text-[11px] font-semibold text-rose-50 transition hover:bg-rose-400/10"
          >
            <span>Coba lagi</span>
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

function ReferenceHarvesterPanelView() {
  const consoleState = useReferenceConsole();
  const {
    references,
    refsQuery,
    refsMeta,
    taxonomy,
    jobs,
    dataSource,
    loadingRefs,
    loadingJobs,
    taxonomyLoading,
    refsError,
    jobsError,
    taxonomyError,
    toasts,
    dismissToast,
    loadReferences,
    loadJobs,
    loadTaxonomy,
    setStatus,
    reclassify,
    deleteReference,
    saveReference,
    uploadFiles,
  } = consoleState;

  const [busyMode, setBusyMode] = useState<HarvestMode | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<"approve" | "reject" | "reclassify" | null>(null);
  const [editing, setEditing] = useState<AdminReference | null>(null);
  const [deleting, setDeleting] = useState<AdminReference | null>(null);
  const [deletingBusy, setDeletingBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [refreshingJobs, setRefreshingJobs] = useState(false);

  const runHarvest = useCallback(
    async (mode: "all-styles" | "keywords" | "urls", payload: Record<string, unknown>) => {
      setBusyMode(mode);
      try {
        const result = await apiPostJson<{ job_id?: string; status?: string }>(
          mode === "all-styles"
            ? "/admin/references/harvest-all-styles"
            : mode === "keywords"
              ? "/admin/references/harvest-keywords"
              : "/admin/references/ingest-urls",
          payload,
        );
        await loadJobs();
        if (result?.status !== "queued" && result?.status !== "running") {
          await loadReferences();
        }
        consoleState.pushToast(
          "success",
          "Harvest dijalankan",
          `Job ${result?.job_id ?? "baru"} dibuat. Menunggu status job…`,
        );
      } catch (err) {
        consoleState.pushToast("error", "Gagal memulai harvest", errorMessage(err));
      } finally {
        setBusyMode(null);
      }
    },
    [loadJobs, loadReferences, consoleState],
  );

  const handleUploadFiles = useCallback(
    async (
      files: File[],
      options: { autoApprove: boolean },
      onProgress: (progress: UploadProgress) => void,
      onResults?: (items: UploadResultItem[]) => void,
    ) => {
      setBusyMode("upload");
      try {
        await uploadFiles(files, options.autoApprove, onProgress, onResults);
        consoleState.pushToast("success", "Upload selesai", `${files.length} file diproses.`);
      } catch (err) {
        consoleState.pushToast("error", "Upload sebagian gagal", errorMessage(err));
      } finally {
        setBusyMode(null);
      }
    },
    [consoleState, uploadFiles],
  );

  const handleRefsQuery = useCallback(
    (patch: Partial<RefsQuery>) => {
      void loadReferences(patch);
    },
    [loadReferences],
  );

  const handleStatus = useCallback(
    async (ref: AdminReference, status: ReferenceStatus) => {
      setBusyId(ref.id);
      setBusyAction(status === "approved" ? "approve" : "reject");
      await setStatus(ref, status);
      setBusyId(null);
      setBusyAction(null);
    },
    [setStatus],
  );

  const handleReclassify = useCallback(
    async (ref: AdminReference) => {
      setBusyId(ref.id);
      setBusyAction("reclassify");
      await reclassify(ref);
      setBusyId(null);
      setBusyAction(null);
    },
    [reclassify],
  );

  const handleDeleteConfirm = useCallback(async () => {
    if (!deleting) return;
    setDeletingBusy(true);
    setDeleteError(null);
    const failure = await deleteReference(deleting);
    setDeletingBusy(false);
    if (failure) {
      // Biarkan dialog tetap terbuka dengan pesan inline; halaman tidak crash.
      setDeleteError(failure);
      return;
    }
    setDeleting(null);
  }, [deleting, deleteReference]);

  const handleDeleteClose = useCallback(() => {
    setDeleting(null);
    setDeleteError(null);
  }, []);

  const handleRefreshJobs = useCallback(async () => {
    setRefreshingJobs(true);
    try {
      await loadJobs();
    } finally {
      setRefreshingJobs(false);
    }
  }, [loadJobs]);

  const [cleaningJobs, setCleaningJobs] = useState(false);
  const handleCleanupJobs = useCallback(async () => {
    const confirmed = window.confirm(
      "Hapus semua riwayat harvest job yang sudah selesai? Job aktif tidak terpengaruh.",
    );
    if (!confirmed) return;
    setCleaningJobs(true);
    try {
      await apiDelete("/admin/references/harvest-jobs");
      await loadJobs();
      consoleState.pushToast("success", "Riwayat dibersihkan", "Job selesai dihapus dari riwayat.");
    } catch (err) {
      consoleState.pushToast("error", "Gagal membersihkan riwayat", errorMessage(err));
    } finally {
      setCleaningJobs(false);
    }
  }, [consoleState, loadJobs]);

  const hasActiveJob = jobs.some(isActiveJob);
  const activeJobsCount = jobs.filter(isActiveJob).length;

  return (
    <div className="w-full min-w-0 max-w-full space-y-6 overflow-x-clip">
      <header className="relative overflow-hidden rounded-3xl border border-white/10 bg-gradient-to-br from-cyan-400/[0.08] via-[#070912] to-fuchsia-400/[0.08] p-5 sm:p-6">
        <div className="relative z-10 flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="h-2 w-2 animate-pulse rounded-full bg-gradient-to-r from-cyan-300 to-fuchsia-400 shadow-[0_0_14px_#00F0FF]" />
              <p className="font-mono text-[10px] uppercase tracking-[0.25em] text-cyan-200/80">
                Admin Console · Phase 3C-2
              </p>
            </div>
            <h2 className="mt-2 text-xl font-bold text-[#F8FAFC] sm:text-2xl">
              Galeri Referensi &amp; Harvester
            </h2>
            <p className="mt-1 max-w-2xl text-[11px] leading-relaxed text-slate-400">
              Panen otomatis, pantau job real-time, dan moderasi referensi kurasi dengan Style DNA
              multi-dimensi.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <span
              className="notranslate rounded-full border border-white/10 bg-white/[0.04] px-3 py-1.5 text-[10px] text-slate-300"
              translate="no"
            >
              <span>{loadingRefs ? "…" : refsMeta.total}</span>
              <span> referensi</span>
            </span>
            <span
              className={`notranslate rounded-full border px-3 py-1.5 text-[10px] ${
                activeJobsCount > 0
                  ? "border-cyan-300/30 bg-cyan-400/10 text-cyan-100"
                  : "border-white/10 bg-white/[0.04] text-slate-300"
              }`}
              translate="no"
            >
              {loadingJobs ? (
                <span>…</span>
              ) : (
                <>
                  <span>{activeJobsCount}</span>
                  <span> aktif · </span>
                  <span>{jobs.length}</span>
                  <span> riwayat</span>
                </>
              )}
            </span>
            <button
              type="button"
              onClick={() => {
                void loadReferences();
                void loadJobs();
                void loadTaxonomy();
              }}
              className="inline-flex items-center gap-1.5 rounded-full border border-cyan-300/30 bg-cyan-400/10 px-3 py-1.5 text-[10px] font-semibold text-cyan-50 transition hover:bg-cyan-400/20"
            >
              <Icon name="refresh" className="h-3.5 w-3.5" />
              Refresh Semua
            </button>
          </div>
        </div>
        <div className="pointer-events-none absolute -right-16 -top-16 h-48 w-48 rounded-full bg-cyan-400/10 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-20 -left-10 h-48 w-48 rounded-full bg-fuchsia-400/10 blur-3xl" />
      </header>

      <SectionCard
        index="01"
        title="Harvester Control Deck"
        subtitle="Empat mode ingesti. Semua tindakan memakai autentikasi admin dan mengikuti kontrak backend yang ada."
      >
        <HarvestControlDeck
          taxonomy={taxonomy}
          busyMode={busyMode}
          onStartHarvest={runHarvest}
          onUploadFiles={handleUploadFiles}
        />
      </SectionCard>

      <JobMonitor
        jobs={jobs}
        loading={loadingJobs}
        error={jobsError}
        hasActiveJob={hasActiveJob}
        onRefresh={handleRefreshJobs}
        refreshing={refreshingJobs}
        onCleanup={handleCleanupJobs}
        cleaning={cleaningJobs}
      />

      <ModerationGrid
        references={references}
        query={refsQuery}
        meta={refsMeta}
        onQueryChange={handleRefsQuery}
        taxonomy={taxonomy}
        taxonomyLoading={taxonomyLoading}
        taxonomyError={taxonomyError}
        loading={loadingRefs}
        error={refsError}
        dataSource={dataSource}
        onRetry={loadReferences}
        onStatus={handleStatus}
        onReclassify={handleReclassify}
        onDelete={setDeleting}
        onEdit={setEditing}
        busyId={busyId}
        busyAction={busyAction}
      />

      {editing && (
        <EditReferenceModal
          reference={editing}
          taxonomy={taxonomy}
          onClose={() => setEditing(null)}
          onSave={(patch) => saveReference(editing.id, patch)}
        />
      )}

      <DeleteConfirmDialog
        reference={deleting}
        onClose={handleDeleteClose}
        onConfirm={handleDeleteConfirm}
        busy={deletingBusy}
        error={deleteError}
      />

      <ToastStack toasts={toasts} onDismiss={dismissToast} />

      {taxonomyError && (
        <p className="text-[10px] text-slate-600">
          <span>Taksonomi tidak tersedia: </span>
          <span>{taxonomyError}</span>
        </p>
      )}
    </div>
  );
}

export function ReferenceHarvesterPanel() {
  return (
    <PanelErrorBoundary>
      <ReferenceHarvesterPanelView />
    </PanelErrorBoundary>
  );
}