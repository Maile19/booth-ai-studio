"use client";

import { useRef, useState } from "react";

import {
  apiPostForm,
  ApiError,
  ASSET_CATEGORIES,
  type AssetCategory,
  type AssetUploadResult,
} from "@/lib/api";

const MAX_BYTES = 10 * 1024 * 1024;
const ALLOWED = ["image/jpeg", "image/png", "image/webp"];

type Props = { onUploaded: (asset: AssetUploadResult) => void };

export default function AssetUploadForm({ onUploaded }: Props) {
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [name, setName] = useState("");
  const [category, setCategory] = useState<AssetCategory>("chair");
  const [dims, setDims] = useState({ l: "", w: "", h: "" });
  const [touched, setTouched] = useState(false);
  const [price, setPrice] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<string[]>([]);
  const [result, setResult] = useState<AssetUploadResult | null>(null);
  const [busy, setBusy] = useState(false);

  const dimsComplete = [dims.l, dims.w, dims.h].every((v) => Number(v) > 0);
  const canSubmit = Boolean(file) && dimsComplete && !busy;

  function pickFile(f: File | null) {
    setError(null);
    setResult(null);
    if (!f) return;
    if (!ALLOWED.includes(f.type)) {
      setFile(null);
      setError("Format harus JPG, PNG, atau WEBP.");
      return;
    }
    if (f.size > MAX_BYTES) {
      setFile(null);
      setError(`Ukuran ${(f.size / 1024 / 1024).toFixed(1)} MB melebihi batas 10 MB.`);
      return;
    }
    setFile(f);
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setPreviewUrl(URL.createObjectURL(f));
    if (!name) setName(f.name.replace(/\.[^.]+$/, ""));
  }

  function clearFile() {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setPreviewUrl(null);
    setFile(null);
    if (fileRef.current) fileRef.current.value = "";
  }

  function setDim(key: "l" | "w" | "h", value: string) {
    setDims((prev) => ({ ...prev, [key]: value }));
    setTouched(true);
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (!file) return setError("Pilih foto barang terlebih dahulu.");
    if (!dimsComplete) return setError("Dimensi fisik (P, L, T) wajib diisi dan lebih dari 0.");

    setBusy(true);
    setError(null);
    setFieldErrors([]);
    setResult(null);

    const form = new FormData();
    form.append("file", file);
    form.append("name", name.trim() || "Aset tanpa nama");
    form.append("category", category);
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
        <span className="text-[11px] uppercase tracking-wider text-slate-400">
          Foto barang <span className="text-sky-400">*</span>
        </span>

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

        <p className="text-[11px] leading-relaxed text-slate-500">
          Background dihapus oleh API eksternal (BiRefNet/RMBG), bukan model lokal di VPS.
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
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
            onChange={(e) => setCategory(e.target.value as AssetCategory)}
            className="rounded-xl border border-slate-800 bg-slate-900/60 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-sky-500"
          >
            {ASSET_CATEGORIES.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </select>
        </div>
      </div>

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
          {busy ? "Mengunggah…" : "Upload aset"}
        </button>
        {!canSubmit && !busy && (
          <span className="text-[11px] text-slate-400">
            {!file ? "Pilih foto barang dulu" : "Lengkapi dimensi P × L × T"}
          </span>
        )}
      </div>
    </form>
  );
}
