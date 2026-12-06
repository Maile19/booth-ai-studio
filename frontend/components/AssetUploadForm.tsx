"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  apiGet,
  apiPostForm,
  ApiError,
  PLACEMENT_ZONE_LABELS,
  type AssetCategoryOption,
  type AssetUploadResult,
} from "@/lib/api";

const MAX_BYTES = 10 * 1024 * 1024;
const ALLOWED = ["image/jpeg", "image/png", "image/webp"];

const ZONE_OPTIONS = Object.entries(PLACEMENT_ZONE_LABELS).map(([value, label]) => ({
  value,
  label,
}));

type AssetClassifyResult = {
  category_slug: string;
  placement_zone: string;
  suggested_name_id?: string | null;
  estimated_width_cm?: number | null;
  estimated_depth_cm?: number | null;
  estimated_height_cm?: number | null;
  confidence?: number;
  source?: string;
};

type Props = { onUploaded: (asset: AssetUploadResult) => void };

export default function AssetUploadForm({ onUploaded }: Props) {
  const fileRef = useRef<HTMLInputElement>(null);
  const classifySeq = useRef(0);
  const bgRunIdRef = useRef(0);
  const previewUrlRef = useRef<string | null>(null);

  const [file, setFile] = useState<File | null>(null);
  const [nobgFile, setNobgFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [name, setName] = useState("");
  const [category, setCategory] = useState("");
  const [placementZone, setPlacementZone] = useState("");
  const [dims, setDims] = useState({ l: "", w: "", h: "" });
  const [touched, setTouched] = useState(false);
  const [price, setPrice] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<string[]>([]);
  const [result, setResult] = useState<AssetUploadResult | null>(null);
  const [busy, setBusy] = useState(false);

  const [categories, setCategories] = useState<AssetCategoryOption[]>([]);
  const [categoriesLoading, setCategoriesLoading] = useState(true);
  const [categoriesError, setCategoriesError] = useState<string | null>(null);
  const [autoDetected, setAutoDetected] = useState(false);
  const [classifying, setClassifying] = useState(false);
  const [classifyNote, setClassifyNote] = useState<string | null>(null);

  const loadCategories = useCallback(async () => {
    setCategoriesLoading(true);
    setCategoriesError(null);
    try {
      const data = await apiGet<AssetCategoryOption[]>("/taxonomy/asset-categories");
      setCategories(data);
      if (data.length > 0) {
        setCategory((prev) => prev || data[0].slug);
        setPlacementZone((prev) => prev || data[0].placement_zone);
      }
    } catch (err) {
      setCategoriesError(err instanceof Error ? err.message : "Gagal memuat kategori");
    } finally {
      setCategoriesLoading(false);
    }
  }, []);

  useEffect(() => {
    (async () => {
      await loadCategories();
    })();
  }, [loadCategories]);

  const [isRemovingBg, setIsRemovingBg] = useState(false);
  const [bgProgress, setBgProgress] = useState(0);
  const [bgStage, setBgStage] = useState<"download" | "process">("download");
  const [bgError, setBgError] = useState<string | null>(null);

  const replacePreviewUrl = useCallback((nextUrl: string | null) => {
    if (previewUrlRef.current) {
      URL.revokeObjectURL(previewUrlRef.current);
    }
    previewUrlRef.current = nextUrl;
    setPreviewUrl(nextUrl);
  }, []);

  useEffect(() => {
    return () => {
      bgRunIdRef.current += 1;
      if (previewUrlRef.current) {
        URL.revokeObjectURL(previewUrlRef.current);
        previewUrlRef.current = null;
      }
    };
  }, []);

  const dimsComplete = [dims.l, dims.w, dims.h].every((v) => Number(v) > 0);
  const canSubmit =
    Boolean(file) && Boolean(category) && dimsComplete && !busy && !categoriesLoading && !isRemovingBg;

  const classify = useCallback(async (fileToUse: File, nameHint: string) => {
    const seq = ++classifySeq.current;
    setClassifying(true);
    setClassifyNote(null);
    let failed = false;

    const request = (async () => {
      const form = new FormData();
      form.append("file", fileToUse);
      form.append("name_hint", nameHint);
      return apiPostForm<AssetClassifyResult>("/assets/auto-classify", form);
    })().catch(() => {
      failed = true;
      return null;
    });

    // Jangan biarkan badge/menu hang kalau vision API lambat.
    let timeoutId: ReturnType<typeof setTimeout> | undefined;
    const timeout = new Promise<null>((resolve) => {
      timeoutId = setTimeout(() => resolve(null), 15000);
    });
    const result = await Promise.race([request, timeout]);
    if (timeoutId) clearTimeout(timeoutId);

    if (result === null) {
      if (seq === classifySeq.current) {
        classifySeq.current += 1;
        setClassifying(false);
        setClassifyNote(
          failed ? "Auto-detect gagal — lanjutkan manual." : "Auto-detect timeout — lanjutkan manual.",
        );
      }
      return;
    }
    if (seq !== classifySeq.current) return;

    setCategory(result.category_slug);
    setPlacementZone(result.placement_zone);
    setAutoDetected(true);
    setName((prev) => prev.trim() ? prev : result.suggested_name_id?.trim() || prev);
    setDims((prev) => ({
      l: prev.l.trim() ? prev.l : result.estimated_depth_cm != null ? String(result.estimated_depth_cm) : prev.l,
      w: prev.w.trim() ? prev.w : result.estimated_width_cm != null ? String(result.estimated_width_cm) : prev.w,
      h: prev.h.trim() ? prev.h : result.estimated_height_cm != null ? String(result.estimated_height_cm) : prev.h,
    }));
    setClassifying(false);
  }, []);

  const runBgRemoval = useCallback(
    async (sourceFile: File, runId: number) => {
      setIsRemovingBg(true);
      setBgProgress(0);
      setBgStage("download");
      setBgError(null);
      try {
        const { removeBackground } = await import("@/lib/bgRemoval");
        const processedBlob = await removeBackground(sourceFile, (progress, key) => {
          if (bgRunIdRef.current !== runId) return;
          setBgProgress(progress);
          setBgStage(key?.startsWith("fetch:") ? "download" : "process");
        });
        if (bgRunIdRef.current !== runId) return;
        const processedPng = new File(
          [processedBlob],
          sourceFile.name.replace(/\.[^.]+$/, "") + "_nobg.png",
          { type: "image/png" },
        );
        setNobgFile(processedPng);
        replacePreviewUrl(URL.createObjectURL(processedPng));
      } catch (e) {
        if (bgRunIdRef.current !== runId) return;
        console.warn("BG removal failed, falling back:", e);
        setNobgFile(null);
        setBgError("Penghapusan background AI gagal — gambar asli tetap siap diunggah.");
      } finally {
        if (bgRunIdRef.current === runId) {
          setIsRemovingBg(false);
          setBgProgress(0);
        }
      }
    },
    [replacePreviewUrl],
  );

  function skipBgRemoval() {
    bgRunIdRef.current += 1;
    setIsRemovingBg(false);
    setBgProgress(0);
    setNobgFile(null);
    setBgError("Penghapusan background dilewati — mengunggah foto asli.");
  }

  function pickFile(f: File | null) {
    const runId = ++bgRunIdRef.current;
    setError(null);
    setResult(null);
    setClassifyNote(null);
    setBgError(null);
    setNobgFile(null);
    setIsRemovingBg(false);
    setBgProgress(0);
    if (!f) return;
    if (!ALLOWED.includes(f.type)) {
      setFile(null);
      replacePreviewUrl(null);
      setError("Format harus JPG, PNG, atau WEBP.");
      return;
    }
    if (f.size > MAX_BYTES) {
      setFile(null);
      replacePreviewUrl(null);
      setError(`Ukuran ${(f.size / 1024 / 1024).toFixed(1)} MB melebihi batas 10 MB.`);
      return;
    }

    const derivedName = name.trim() ? name : f.name.replace(/\.[^.]+$/, "");
    setFile(f);
    replacePreviewUrl(URL.createObjectURL(f));
    if (!name) setName(derivedName);
    void classify(f, derivedName);
    void runBgRemoval(f, runId);
  }

  function clearFile() {
    bgRunIdRef.current += 1;
    replacePreviewUrl(null);
    setFile(null);
    setNobgFile(null);
    setIsRemovingBg(false);
    setBgProgress(0);
    setBgError(null);
    if (fileRef.current) fileRef.current.value = "";
  }

  function handleCategoryChange(slug: string) {
    setCategory(slug);
    setAutoDetected(false);
    const next = categories.find((c) => c.slug === slug);
    if (next) setPlacementZone(next.placement_zone);
  }

  function handleZoneChange(zone: string) {
    setPlacementZone(zone);
    setAutoDetected(false);
  }

  function setDim(key: "l" | "w" | "h", value: string) {
    setDims((prev) => ({ ...prev, [key]: value }));
    setTouched(true);
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (isRemovingBg) return;
    if (!file) return setError("Pilih foto barang terlebih dahulu.");
    if (!category) return setError("Pilih kategori aset.");
    if (!dimsComplete) return setError("Dimensi fisik (P, L, T) wajib diisi dan lebih dari 0.");

    setBusy(true);
    setError(null);
    setFieldErrors([]);
    setResult(null);

    const form = new FormData();
    form.append("file", file);
    if (nobgFile) {
      form.append("nobg_file", nobgFile, nobgFile.name);
    }
    form.append("name", name.trim() || "Aset tanpa nama");
    form.append("category", category || "other");
    form.append("category_slug", category);
    form.append("placement_zone", placementZone);
    form.append("dim_length_cm", dims.l);
    form.append("dim_width_cm", dims.w);
    form.append("dim_height_cm", dims.h);
    form.append("estimated_unit_price", price || "0");

    try {
      const asset = await apiPostForm<AssetUploadResult>("/assets", form);
      setResult(asset);
      onUploaded(asset);
      clearFile();
      setName("");
      setDims({ l: "", w: "", h: "" });
      setPrice("");
      setTouched(false);
      setAutoDetected(false);
      setClassifyNote(null);
      if (categories[0]) {
        setCategory(categories[0].slug);
        setPlacementZone(categories[0].placement_zone);
      } else {
        setCategory("");
        setPlacementZone("");
      }
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
        setFieldErrors(err.details);
      } else {
        setError("Upload gagal. Cek koneksi backend.");
      }
    } finally {
      setBusy(false);
    }
  }

  const dimField = (key: "l" | "w" | "h", label: string) => {
    const invalid = touched && !(Number(dims[key]) > 0);
    return (
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`dim-${key}`} className="text-[11px] uppercase tracking-wider text-slate-400">
          {label} <span className="text-sky-400">*</span>
        </label>
        <div className="relative">
          <input
            id={`dim-${key}`}
            type="number"
            inputMode="decimal"
            min={0.1}
            step={0.1}
            value={dims[key]}
            onChange={(e) => setDim(key, e.target.value)}
            className={`w-full rounded-xl border bg-slate-900/60 px-4 py-3 pr-11 font-mono text-sm text-slate-100 outline-none transition focus:border-sky-500 ${
              invalid ? "border-red-700" : "border-slate-800"
            }`}
          />
          <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 font-mono text-[10px] text-slate-500">
            cm
          </span>
        </div>
      </div>
    );
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-[11px] uppercase tracking-wider text-slate-400">
            Foto barang <span className="text-sky-400">*</span>
          </span>
          <button
            type="button"
            onClick={() => file && void classify(file, name)}
            disabled={!file || classifying}
            className="rounded-full border border-cyan-300/25 bg-cyan-400/10 px-2.5 py-1 text-[10px] font-semibold text-cyan-200 transition hover:bg-cyan-400/20 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {classifying ? "Mendeteksi…" : "✨ Deteksi AI"}
          </button>
        </div>

        <label
          htmlFor="asset-file"
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            pickFile(e.dataTransfer.files?.[0] ?? null);
          }}
          className={`flex cursor-pointer items-center gap-4 rounded-xl border border-dashed px-4 py-4 transition ${
            dragging
              ? "border-sky-400 bg-sky-500/10"
              : file
                ? "border-slate-600 bg-slate-900/50"
                : "border-slate-700 bg-slate-900/30 hover:border-slate-500"
          }`}
        >
          {previewUrl ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={previewUrl}
              alt="pratinjau"
              style={
                nobgFile
                  ? {
                      backgroundImage:
                        "linear-gradient(45deg, #1e293b 25%, transparent 25%), linear-gradient(-45deg, #1e293b 25%, transparent 25%), linear-gradient(45deg, transparent 75%, #1e293b 75%), linear-gradient(-45deg, transparent 75%, #1e293b 75%)",
                      backgroundSize: "12px 12px",
                      backgroundPosition: "0 0, 0 6px, 6px -6px, -6px 0",
                    }
                  : undefined
              }
              className="h-16 w-16 shrink-0 rounded-lg border border-slate-700 bg-slate-950 object-contain"
            />
          ) : (
            <span className="flex h-16 w-16 shrink-0 items-center justify-center rounded-lg border border-slate-700 bg-slate-950 text-xl text-slate-500">
              +
            </span>
          )}
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm text-slate-200">
              {file ? file.name : "Pilih file atau tarik ke sini"}
            </span>
            <span className="mt-0.5 block text-[11px] text-slate-400">
              {file
                ? `${(file.size / 1024).toFixed(0)} KB · klik untuk mengganti`
                : "JPG / PNG / WEBP · maks 10 MB"}
            </span>
          </span>
          <input
            id="asset-file"
            ref={fileRef}
            type="file"
            accept="image/jpeg,image/png,image/webp"
            onChange={(e) => pickFile(e.target.files?.[0] ?? null)}
            className="sr-only"
          />
        </label>

        <div className="flex flex-wrap items-center gap-2">
          {isRemovingBg && (
            <div className="flex items-center gap-2 w-full max-w-xs">
              <div className="flex flex-1 flex-col gap-1">
                <span className="text-[10px] text-sky-300">
                  {bgStage === "download"
                    ? `Mengunduh model AI (${bgProgress}%)...`
                    : bgProgress < 100
                      ? `Menghapus background (${bgProgress}%)...`
                      : "Finalisasi..."}
                </span>
                <div className="h-1 w-full bg-slate-800 rounded-full overflow-hidden">
                  <div className="h-full bg-sky-500 transition-all duration-300" style={{ width: `${bgProgress}%` }} />
                </div>
              </div>
              <button
                type="button"
                onClick={skipBgRemoval}
                className="shrink-0 rounded-full border border-slate-700 bg-slate-900/70 px-2.5 py-1 text-[10px] font-medium text-slate-300 transition hover:border-slate-500 hover:text-white"
              >
                Lewati
              </button>
            </div>
          )}
          {nobgFile && !isRemovingBg && (
            <span className="rounded-full border border-emerald-400/25 bg-emerald-400/10 px-2 py-0.5 text-[10px] font-medium text-emerald-200">
              Background dihapus
            </span>
          )}
          {bgError && !isRemovingBg && (
            <span className="rounded-full border border-amber-400/25 bg-amber-400/10 px-2 py-0.5 text-[10px] font-medium text-amber-200">
              {bgError}
            </span>
          )}
          {classifying && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-300/25 bg-cyan-400/10 px-2 py-0.5 text-[10px] font-medium text-cyan-200">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-cyan-300 shadow-[0_0_8px_#00F0FF]" />
              Mendeteksi kategori AI...
            </span>
          )}
          {autoDetected && !classifying && !isRemovingBg && (
            <span className="rounded-full border border-fuchsia-300/25 bg-fuchsia-400/10 px-2 py-0.5 text-[10px] font-medium text-fuchsia-200">
              Terdeteksi AI
            </span>
          )}
          {classifyNote && <span className="text-[10px] text-slate-500">{classifyNote}</span>}
        </div>

        <p className="text-[11px] leading-relaxed text-slate-500">
          Background dihapus secara otomatis di browser menggunakan AI.
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5 sm:col-span-2">
          <label htmlFor="asset-name" className="text-[11px] uppercase tracking-wider text-slate-400">
            Nama barang
          </label>
          <input
            id="asset-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={120}
            placeholder="Kursi Futura"
            className="rounded-xl border border-slate-800 bg-slate-900/60 px-4 py-3 text-sm text-slate-100 outline-none transition placeholder:text-slate-600 focus:border-sky-500"
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="asset-cat" className="text-[11px] uppercase tracking-wider text-slate-400">
            Kategori
          </label>
          <select
            id="asset-cat"
            value={category}
            onChange={(e) => handleCategoryChange(e.target.value)}
            disabled={categoriesLoading}
            className="rounded-xl border border-slate-800 bg-slate-900/60 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-sky-500 disabled:opacity-60"
          >
            {categoriesLoading && <option value="">Memuat kategori…</option>}
            {categoriesError && <option value="">Gagal memuat kategori</option>}
            {categories.map((c) => (
              <option key={c.slug} value={c.slug}>
                {c.name_id}
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="asset-zone" className="text-[11px] uppercase tracking-wider text-slate-400">
            Zona Penempatan
          </label>
          <select
            id="asset-zone"
            value={placementZone}
            onChange={(e) => handleZoneChange(e.target.value)}
            disabled={categoriesLoading}
            className="rounded-xl border border-slate-800 bg-slate-900/60 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-sky-500 disabled:opacity-60"
          >
            <option value="">{categoriesLoading ? "Memuat…" : "Pilih zona"}</option>
            {ZONE_OPTIONS.map((zone) => (
              <option key={zone.value} value={zone.value}>
                {zone.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      {categoriesError && (
        <div className="rounded-xl border border-amber-400/20 bg-amber-400/10 px-3 py-2 text-[11px] text-amber-200">
          Gagal memuat kategori: {categoriesError}{" "}
          <button type="button" onClick={() => void loadCategories()} className="underline">
            Coba lagi
          </button>
        </div>
      )}

      <fieldset className="flex flex-col gap-1.5">
        <legend className="mb-1 text-[11px] uppercase tracking-wider text-slate-400">
          Dimensi fisik asli <span className="text-sky-400">*</span>
        </legend>
        <div className="grid gap-3 sm:grid-cols-3">
          {dimField("l", "Panjang")}
          {dimField("w", "Lebar")}
          {dimField("h", "Tinggi")}
        </div>
        {touched && !dimsComplete && (
          <p className="text-[11px] text-red-300/90">
            Ketiga dimensi wajib diisi — dipakai untuk skala nyata di kanvas.
          </p>
        )}
      </fieldset>

      <div className="flex flex-col gap-1.5">
        <label htmlFor="asset-price" className="text-[11px] uppercase tracking-wider text-slate-400">
          Harga satuan (opsional)
        </label>
        <div className="relative w-full sm:w-56">
          <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 font-mono text-[11px] text-slate-500">
            Rp
          </span>
          <input
            id="asset-price"
            type="number"
            min={0}
            step={1000}
            value={price}
            onChange={(e) => setPrice(e.target.value)}
            placeholder="0"
            className="w-full rounded-xl border border-slate-800 bg-slate-900/60 py-3 pl-10 pr-4 font-mono text-sm text-slate-100 outline-none transition placeholder:text-slate-600 focus:border-sky-500"
          />
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-900/60 bg-red-950/40 px-4 py-3 text-sm text-red-200">
          <div>{error}</div>
          {fieldErrors.length > 0 && (
            <ul className="mt-1 list-inside list-disc text-xs text-red-300/80">
              {fieldErrors.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      {result && (
        <div className="rounded-xl border border-emerald-900/60 bg-emerald-950/30 px-4 py-3 text-xs text-emerald-200">
          <div className="font-medium">
            {result.name} tersimpan · {result.dim_length_cm}×{result.dim_width_cm}×
            {result.dim_height_cm} cm
          </div>
          <div className="mt-1 text-emerald-300/80">
            {result.category_slug ? `${result.category_slug} · ${result.placement_zone ?? "—"} · ` : ""}
            background removal: <span className="font-mono">{result.bg_removal_status}</span>
            {result.bg_removal_reason ? ` — ${result.bg_removal_reason}` : ""}
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <button
          type="submit"
          disabled={!canSubmit}
          className="rounded-xl bg-sky-500 px-6 py-3 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 disabled:cursor-not-allowed disabled:bg-sky-500/25 disabled:text-sky-200/70 disabled:ring-1 disabled:ring-inset disabled:ring-sky-700"
        >
          {busy ? "Mengunggah…" : isRemovingBg ? "Menghapus background…" : "Upload aset"}
        </button>
        {!canSubmit && !busy && (
          <span className="text-[11px] text-slate-400">
            {categoriesLoading
              ? "Memuat kategori…"
              : isRemovingBg
                ? "Menunggu penghapusan background (atau klik Lewati)"
                : !file
                  ? "Pilih foto barang dulu"
                  : !category
                    ? "Pilih kategori aset"
                    : "Lengkapi dimensi P × L × T"}
          </span>
        )}
      </div>
    </form>
  );
}