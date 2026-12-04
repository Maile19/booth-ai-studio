"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { apiPostJson, ApiError, BOOTH_PRESETS, BOOTH_TYPES, type BoothType, type Project } from "@/lib/api";

type PresetKey = "3x3" | "3x6" | "6x6" | "custom";

const DEFAULTS: Record<Exclude<PresetKey, "custom">, { w: number; l: number; h: number }> = {
  "3x3": { w: 300, l: 300, h: 250 },
  "3x6": { w: 300, l: 600, h: 250 },
  "6x6": { w: 600, l: 600, h: 300 },
};

export default function BoothSetupForm() {
  const router = useRouter();
  const [title, setTitle] = useState("");
  const [preset, setPreset] = useState<PresetKey>("3x3");
  const [dims, setDims] = useState(DEFAULTS["3x3"]);
  const [boothType, setBoothType] = useState<BoothType>("inline");
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);

  function choosePreset(key: PresetKey) {
    setPreset(key);
    if (key !== "custom") setDims(DEFAULTS[key]);
  }

  function setDim(field: "w" | "l" | "h", raw: string) {
    const value = Number(raw);
    setDims((prev) => ({ ...prev, [field]: Number.isFinite(value) ? value : 0 }));
    setPreset("custom");
  }

  const area = ((dims.w / 100) * (dims.l / 100)).toFixed(1);
  const volume = ((dims.w / 100) * (dims.l / 100) * (dims.h / 100)).toFixed(1);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setFieldErrors([]);
    try {
      const project = await apiPostJson<Project>("/projects", {
        title: title.trim() || "Booth Tanpa Judul",
        preset,
        booth_width_cm: Math.round(dims.w),
        booth_length_cm: Math.round(dims.l),
        booth_height_cm: Math.round(dims.h),
        booth_type: boothType,
      });
      router.push(`/projects/${project.id}`);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
        setFieldErrors(err.details);
      } else {
        setError("Gagal menyimpan project. Cek koneksi backend.");
      }
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-8">
      <section className="flex flex-col gap-3">
        <label htmlFor="title" className="text-xs uppercase tracking-widest text-slate-500">
          Nama project
        </label>
        <input
          id="title"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Contoh: Booth Tech Summit 2026"
          maxLength={120}
          className="rounded-xl border border-slate-800 bg-slate-900/60 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-sky-500"
        />
      </section>

      <section className="flex flex-col gap-3">
        <span className="text-xs uppercase tracking-widest text-slate-500">Ukuran booth</span>
        <div className="grid gap-3 sm:grid-cols-4">
          {BOOTH_PRESETS.map((p) => (
            <button
              key={p.key}
              type="button"
              onClick={() => choosePreset(p.key)}
              className={`rounded-xl border px-4 py-3 text-left transition ${
                preset === p.key
                  ? "border-sky-500 bg-sky-500/10"
                  : "border-slate-800 bg-slate-900/40 hover:border-slate-600"
              }`}
            >
              <div className="text-sm font-medium text-slate-100">{p.label}</div>
              <div className="mt-0.5 text-[11px] text-slate-500">{p.dims}</div>
            </button>
          ))}
          <button
            type="button"
            onClick={() => choosePreset("custom")}
            className={`rounded-xl border px-4 py-3 text-left transition ${
              preset === "custom"
                ? "border-sky-500 bg-sky-500/10"
                : "border-slate-800 bg-slate-900/40 hover:border-slate-600"
            }`}
          >
            <div className="text-sm font-medium text-slate-100">Custom</div>
            <div className="mt-0.5 text-[11px] text-slate-500">Isi P × L × T sendiri</div>
          </button>
        </div>
      </section>

      <section className="grid gap-4 sm:grid-cols-3">
        {[
          { key: "w" as const, label: "Panjang (P)", min: 50, max: 3000 },
          { key: "l" as const, label: "Lebar (L)", min: 50, max: 3000 },
          { key: "h" as const, label: "Tinggi (T)", min: 100, max: 800 },
        ].map((f) => (
          <div key={f.key} className="flex flex-col gap-2">
            <label htmlFor={`dim-${f.key}`} className="text-xs uppercase tracking-widest text-slate-500">
              {f.label} — cm
            </label>
            <input
              id={`dim-${f.key}`}
              type="number"
              inputMode="numeric"
              min={f.min}
              max={f.max}
              value={dims[f.key]}
              onChange={(e) => setDim(f.key, e.target.value)}
              className="rounded-xl border border-slate-800 bg-slate-900/60 px-4 py-3 font-mono text-sm text-slate-100 outline-none transition focus:border-sky-500"
            />
            <span className="text-[11px] text-slate-600">
              {f.min}–{f.max} cm
            </span>
          </div>
        ))}
      </section>

      <section className="flex flex-col gap-3">
        <span className="text-xs uppercase tracking-widest text-slate-500">Tipe bukaan</span>
        <div className="grid gap-3 sm:grid-cols-4">
          {BOOTH_TYPES.map((t) => (
            <button
              key={t.value}
              type="button"
              onClick={() => setBoothType(t.value)}
              className={`rounded-xl border px-4 py-3 text-left transition ${
                boothType === t.value
                  ? "border-sky-500 bg-sky-500/10"
                  : "border-slate-800 bg-slate-900/40 hover:border-slate-600"
              }`}
            >
              <div className="text-sm font-medium text-slate-100">{t.label}</div>
              <div className="mt-0.5 text-[11px] text-slate-500">{t.hint}</div>
            </button>
          ))}
        </div>
      </section>

      <div className="rounded-xl border border-slate-800 bg-slate-900/40 px-4 py-3 font-mono text-xs text-slate-400">
        luas lantai <span className="text-sky-300">{area} m²</span> · volume{" "}
        <span className="text-sky-300">{volume} m³</span> · keliling bukaan{" "}
        <span className="text-sky-300">
          {(
            (dims.w / 100) *
            (boothType === "inline" ? 1 : boothType === "corner" ? 2 : boothType === "peninsula" ? 3 : 4)
          ).toFixed(1)}{" "}
          m
        </span>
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

      <button
        type="submit"
        disabled={saving}
        className="w-fit rounded-xl bg-sky-500 px-6 py-3 text-sm font-medium text-slate-950 transition hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-50"
      >
        {saving ? "Menyimpan…" : "Buat project"}
      </button>
    </form>
  );
}
