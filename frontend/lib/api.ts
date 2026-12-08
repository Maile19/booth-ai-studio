// Klien API bertipe. Semua panggilan lewat /api/* yang di-proxy ke FastAPI (port 8001).
import type { ViewId, ViewsState } from "./viewport-projection";

async function getHeaders() {
  const token = typeof window !== "undefined" ? localStorage.getItem("token") : null;
  return token ? { "Authorization": `Bearer ${token}` } : { "Authorization": "" };
}

export type BoothType = "inline" | "corner" | "peninsula" | "island";
/** Legacy kategori aset; backend kini memakai slug kanonik dari asset_categories. */
export type AssetCategory = string;

export type PlacementZone = "floor" | "wall" | "ceiling" | "tabletop" | "structural" | "flexible";

export type AssetCategoryOption = {
  id: number;
  slug: string;
  name: string;
  name_id: string;
  placement_zone: PlacementZone;
  default_width_cm: number;
  default_depth_cm: number;
  default_height_cm: number;
  keywords: string[];
};

export const PLACEMENT_ZONE_LABELS: Record<PlacementZone, string> = {
  floor: "Lantai",
  wall: "Dinding",
  ceiling: "Plafon",
  tabletop: "Di Atas Meja/Rak",
  structural: "Struktural",
  flexible: "Fleksibel",
};

export type MetaAiStatus = "generated" | "skipped_no_key" | "failed" | "partial";

export type PreprocessMode = "empty" | "front" | "both";

export type Project = {
  id: string;
  title: string;
  booth_width_cm: number;
  booth_length_cm: number;
  booth_height_cm: number;
  booth_type: BoothType;
  reference_id: string | null;
  /** URL storage PERSISTEN base kanvas hasil generate Meta AI; null = pakai referensi mentah. */
  base_canvas_url: string | null;
  reference_image_url: string | null;
  lighting_preset: string;
  light_intensity: number;
  light_warmth: number;
  light_ambience: number;
  estimated_budget: number;
  created_at: string;
  updated_at: string;
};

export type ProjectDetail = Project & {
  asset_count: number;
  placement_count: number;
  reference_image_url: string | null;
  /** Status generate base kanvas Meta AI (null = endpoint tanpa generate). */
  meta_ai_status: MetaAiStatus | null;
  /** Peringatan ringkas untuk toast frontend (null bila OK). */
  meta_ai_warning: string | null;
};

/** Terapkan referensi + generate base kanvas (tanpa timeout klien; backend hingga 2×75 dtk). */
export async function applyReference(
  projectId: string,
  referenceId: string,
  mode: PreprocessMode = "both",
): Promise<ProjectDetail> {
  return apiPostJson<ProjectDetail>(`/projects/${projectId}/apply-reference`, {
    reference_id: referenceId,
    mode,
  });
}

/** Kanvas 2D aktif: base generate diutamakan, lalu referensi mentah. */
export function resolveBaseCanvasUrl(project: {
  base_canvas_url: string | null;
  reference_image_url: string | null;
}): string | null {
  return project.base_canvas_url ?? project.reference_image_url ?? null;
}

export type Asset = {
  id: string;
  name: string;
  category: AssetCategory;
  category_slug: string | null;
  placement_zone: PlacementZone | null;
  auto_classified: boolean;
  original_url: string;
  nobg_png_url: string | null;
  dim_length_cm: number;
  dim_width_cm: number;
  dim_height_cm: number;
  estimated_unit_price: number;
  created_at: string;
};

export type AssetUploadResult = Asset & {
  bg_removal_status: "done" | "skipped" | "failed";
  bg_removal_reason: string | null;
};

export class ApiError extends Error {
  status: number;
  details: string[];
  constructor(status: number, message: string, details: string[] = []) {
    super(message);
    this.status = status;
    this.details = details;
  }
}

async function toApiError(res: Response): Promise<ApiError> {
  let message = `HTTP ${res.status}`;
  const details: string[] = [];
  try {
    const body = await res.json();
    const detail = body?.detail;
    if (typeof detail === "string") {
      message = detail;
    } else if (Array.isArray(detail)) {
      for (const item of detail) {
        const loc = Array.isArray(item?.loc) ? item.loc.filter((p: unknown) => p !== "body").join(".") : "";
        const msg = String(item?.msg ?? "tidak valid");
        details.push(loc ? `${loc}: ${msg}` : msg);
      }
      message = details[0] ?? message;
    }
  } catch {
    /* body bukan JSON */
  }
  return new ApiError(res.status, message, details);
}

export function clearLocalSession(): void {
  if (typeof window === "undefined") return;
  localStorage.removeItem("token");
}

function goLogin(): void {
  if (typeof window === "undefined") return;
  // eslint-disable-next-line @next/next/no-location-assign-relative-destination
  window.location.href = `/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`;
}

function handleUnauthorized(): void {
  clearLocalSession();
  goLogin();
}

type RequestOptions = { silent401?: boolean };
type ApiRequestInit = Omit<RequestInit, "headers"> & { headers?: Record<string, string> };

async function apiRequest<T>(
  path: string,
  init: ApiRequestInit = {},
  options: RequestOptions = {},
): Promise<T | null> {
  const res = await fetch(`/api${path}`, {
    cache: "no-store",
    ...init,
    headers: { ...await getHeaders(), ...init.headers },
  });
  if (!res.ok) {
    const err = await toApiError(res);
    if (err.status === 401 && !options.silent401) handleUnauthorized();
    throw err;
  }
  if (res.status === 204) return null;
  return (await res.json()) as T;
}

export async function apiGet<T>(path: string, options?: RequestOptions): Promise<T> {
  const data = await apiRequest<T>(path, {}, options);
  if (data === null) throw new ApiError(500, "Respons kosong dari server");
  return data;
}

export async function apiPostJson<T>(path: string, payload: unknown): Promise<T> {
  const data = await apiRequest<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (data === null) throw new ApiError(500, "Respons kosong dari server");
  return data;
}

export async function apiPostForm<T>(path: string, form: FormData): Promise<T> {
  const data = await apiRequest<T>(path, { method: "POST", body: form });
  if (data === null) throw new ApiError(500, "Respons kosong dari server");
  return data;
}

export async function apiDelete(path: string): Promise<void> {
  await apiRequest<void>(path, { method: "DELETE" });
}

export async function logout(): Promise<void> {
  try {
    await fetch("/api/auth/logout", { method: "POST", headers: await getHeaders() });
  } catch {
    /* logout lokal tetap dijalankan walau jaringan gagal */
  }
  if (typeof window !== "undefined") {
    clearLocalSession();
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.href = "/login";
  }
}

export async function bootstrapSession(): Promise<boolean> {
  if (typeof window === "undefined") return false;
  if (window.location.pathname === "/login") return false;
  const token = localStorage.getItem("token");
  if (!token) return false;
  try {
    const res = await fetch("/api/auth/sync-cookie", {
      method: "POST",
      headers: { Authorization: `Bearer ${token}` },
    });
    if (res.status === 401) {
      handleUnauthorized();
      return false;
    }
    return res.ok;
  } catch {
    return false;
  }
}

export type RenderAcceptedResponse = {
  job_id: string;
  status: string;
  mode: string;
};

/** Opsi opsional untuk Spatial Prompt Compiler (tahap 4 final). */
export type SpatialOverrides = {
  reference_id?: string | null;
  lighting_intensity?: number | null;
  lighting_warmth?: number | null;
  lighting_ambience?: number | null;
  /** Skala 0-100 (backend menerima 0-100 atau fraksi 0-1). */
  strict_preservation?: number | null;
};

export type PromptEnhanceRequest = {
  project_id?: string | null;
  prompt_raw: string;
  lighting_preset?: string | null;
  lora_id?: string | null;
} & SpatialOverrides;

export type PromptEnhanceResponse = {
  prompt_enhanced: string;
  negative_prompt: string;
  mode: "mock" | "live";
  provider: string;
  fallback_reason?: string | null;
  context_brief?: string | null;
  /** Metadata Spatial Prompt Compiler (opsional). */
  compiled_summary?: Record<string, unknown> | null;
  zones_used: string[];
  reference_applied: boolean;
};

export async function enhancePrompt(
  payload: PromptEnhanceRequest,
): Promise<PromptEnhanceResponse> {
  return apiPostJson<PromptEnhanceResponse>("/ai/enhance-prompt", payload);
}

export type Reference = {
  id: string;
  source_url: string | null;
  image_url: string;
  thumbnail_url: string | null;
  category_slug: string;
  style_tags: string[];
  color_palette: string[];
  resolution: string | null;
  caption_text: string | null;
  status: "pending" | "approved" | "rejected";
  used_for_training: boolean;
  source_domain: string | null;
  primary_style_slug: string | null;
  category_slugs: string[];
  prompt_blueprint: string | null;
  lighting_profile: string | null;
  quality_score: number | null;
  phash: string | null;
  created_at: string | null;
  updated_at: string | null;
};

/** Ambil satu referensi tanpa memuat seluruh katalog (utamakan >100 referensi). */
export async function apiGetReference(refId: string): Promise<Reference> {
  return apiGet<Reference>(`/references/${encodeURIComponent(refId)}`);
}

export type RenderProviderStatus = {
  provider: "muse_image" | "mock" | "unconfigured";
  model: string;
  live: boolean;
};

/** Status provider render aktif (tanpa secret) untuk badge header studio. */
export async function getRenderStatus(): Promise<RenderProviderStatus> {
  return apiGet<RenderProviderStatus>("/ai/render-status");
}

export type RenderFormFields = {
  composite: Blob;
  protection_mask?: Blob | null;
  layout_guide?: Blob | null;
  prompt_raw: string;
  prompt_enhanced?: string | null;
  strictness_level?: number;
  lighting_preset?: string;
  lora_id?: string | null;
} & SpatialOverrides;

/** Normalisasi preservation ke skala 0-100 (menerima fraksi <=1 dari klien lama). */
export function toPreservationPercent(value: number | null | undefined): number | undefined {
  if (value === undefined || value === null) return undefined;
  const pct = value <= 1 && value > 0 ? Math.round(value * 100) : Math.round(value);
  return Math.max(0, Math.min(100, pct));
}

function appendOptional(form: FormData, key: string, value?: string | null): void {
  if (value !== undefined && value !== null && value !== "") form.append(key, value);
}

function appendOptionalNumber(form: FormData, key: string, value?: number | null): void {
  if (value !== undefined && value !== null && Number.isFinite(value)) {
    form.append(key, String(value));
  }
}

/** Bangun FormData untuk POST /projects/{project_id}/render (multipart). */
export function buildRenderFormData(fields: RenderFormFields): FormData {
  const form = new FormData();
  form.append("composite", fields.composite, "composite.png");
  if (fields.protection_mask) {
    form.append("protection_mask", fields.protection_mask, "protection_mask.png");
  }
  if (fields.layout_guide) {
    form.append("layout_guide", fields.layout_guide, "layout_guide.png");
  }
  form.append("prompt_raw", fields.prompt_raw);
  appendOptional(form, "prompt_enhanced", fields.prompt_enhanced);
  appendOptionalNumber(form, "strictness_level", fields.strictness_level);
  appendOptional(form, "lighting_preset", fields.lighting_preset);
  appendOptional(form, "lora_id", fields.lora_id);
  appendOptional(form, "reference_id", fields.reference_id);
  appendOptionalNumber(form, "lighting_intensity", fields.lighting_intensity);
  appendOptionalNumber(form, "lighting_warmth", fields.lighting_warmth);
  appendOptionalNumber(form, "lighting_ambience", fields.lighting_ambience);
  const strictPct = toPreservationPercent(fields.strict_preservation);
  if (strictPct !== undefined) form.append("strict_preservation", String(strictPct));
  return form;
}

export async function submitRenderJob(
  projectId: string,
  fields: RenderFormFields,
): Promise<RenderAcceptedResponse> {
  return apiPostForm<RenderAcceptedResponse>(
    `/projects/${encodeURIComponent(projectId)}/render`,
    buildRenderFormData(fields),
  );
}

export const BOOTH_TYPES: { value: BoothType; label: string; hint: string }[] = [
  { value: "inline", label: "Inline", hint: "Terbuka di satu sisi depan" },
  { value: "corner", label: "Corner", hint: "Dua sisi terbuka (sudut)" },
  { value: "peninsula", label: "Peninsula", hint: "Tiga sisi terbuka" },
  { value: "island", label: "Island", hint: "Empat sisi terbuka" },
];

export const ASSET_CATEGORIES: { value: AssetCategory; label: string }[] = [
  { value: "chair", label: "Kursi" },
  { value: "table", label: "Meja / Counter" },
  { value: "backdrop", label: "Backdrop" },
  { value: "display", label: "Rak Display" },
  { value: "led", label: "LED / Screen" },
  { value: "other", label: "Lainnya" },
];

export const BOOTH_PRESETS: { key: "3x3" | "3x6" | "6x6"; label: string; dims: string }[] = [
  { key: "3x3", label: "3 × 3 m", dims: "300 × 300 × 250 cm" },
  { key: "3x6", label: "3 × 6 m", dims: "300 × 600 × 250 cm" },
  { key: "6x6", label: "6 × 6 m", dims: "600 × 600 × 300 cm" },
];


export type Placement = {
  id: string;
  project_id: string;
  asset_id: string;
  pos_x_px: number;
  pos_y_px: number;
  width_px: number;
  height_px: number;
  scale_ratio: number;
  rotation_deg: number;
  z_index: number;
  flip_x: boolean;
  is_locked: boolean;
  updated_at: string;
  asset_name: string | null;
  asset_category: string | null;
  asset_image_url: string | null;
  asset_dim_length_cm: number | null;
  asset_dim_width_cm: number | null;
  asset_dim_height_cm: number | null;
};

export async function apiSend<T>(
  method: "POST" | "PATCH" | "PUT" | "DELETE",
  path: string,
  payload?: unknown,
): Promise<T | null> {
  return apiRequest<T>(path, {
    method,
    headers: payload !== undefined ? { "Content-Type": "application/json" } : {},
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
}

export type LightingPreset =
  | "expo_daylight"
  | "warm_boutique"
  | "dramatic_spotlight"
  | "neon_futuristic"
  | "expo_bright"
  | "warm_gallery"
  | "dramatic_spot"
  | "cool_tech"
  | "natural_day";

export type LightingPayload = {
  lighting_preset?: LightingPreset;
  light_intensity?: number;
  light_warmth?: number;
  light_ambience?: number;
};

/** Perbarui lighting proyek secara parsial lewat PATCH. */
export async function updateProjectLighting(
  projectId: string,
  payload: LightingPayload,
): Promise<ProjectDetail> {
  const updated = await apiSend<ProjectDetail>("PATCH", `/projects/${projectId}`, payload);
  if (!updated) throw new ApiError(500, "Respons kosong dari server");
  return updated;
}

/**
 * Unduh PDF layout sheet. Mengembalikan Blob + nama file.
 * Melempar ApiError dengan status 401 bila token tidak valid/expired.
 */
export async function exportProjectPdf(
  projectId: string,
): Promise<{ blob: Blob; fileName: string }> {
  const token = typeof window !== "undefined" ? localStorage.getItem("token") : null;
  const res = await fetch(`/api/projects/${projectId}/export-pdf`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    cache: "no-store",
  });

  if (res.status === 401) {
    handleUnauthorized();
    throw new ApiError(
      401,
      "Sesi sudah berakhir. Silakan login ulang untuk menundukkan PDF.",
    );
  }
  if (!res.ok) throw await toApiError(res);

  const disposition = res.headers.get("Content-Disposition") ?? "";
  const match = disposition.match(/filename="?([^";]+)"?/i);
  const fileName = match?.[1] ?? `booth-layout-${projectId}.pdf`;
  return { blob: await res.blob(), fileName };
}

/** Hasil POST /projects/{id}/views/{view}/render (selalu HTTP 200). */
export type ViewRenderResult = {
  ok: boolean;
  view: string;
  error: string | null;
  views: ViewsState | null;
  base_canvas_url: string | null;
};

/** Render/re-render satu viewport (tanpa timeout klien; backend ~75–150 dtk). */
export async function renderProjectView(
  projectId: string,
  view: ViewId,
  prompt?: string,
): Promise<ViewRenderResult> {
  return apiPostJson<ViewRenderResult>(
    `/projects/${projectId}/views/${view}/render`,
    { prompt: prompt ?? null },
  );
}

/** Blob canvas-state mentah (placements + views + spatial_positions). */
export type CanvasStateRead = {
  canvas_json_state: string | null;
  lighting_preset: string;
  light_intensity: number;
  light_warmth: number;
  light_ambience: number;
  updated_at: string;
};

export async function getCanvasState(projectId: string): Promise<CanvasStateRead> {
  return apiGet<CanvasStateRead>(`/projects/${projectId}/canvas-state`);
}

/** Bila 401 terjadi pada helper biasa, arahkan ke halaman login. */
export function requireLogin(error: unknown): void {
  if (error instanceof ApiError && error.status === 401) {
    handleUnauthorized();
  }
}
