"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import type { ReferenceItem } from "@/components/ReferenceSelectorModal";
import {
  apiPostJson,
  applyReference,
  BOOTH_PRESETS,
  type PreprocessMode,
  type Project,
} from "@/lib/api";

type PreprocessModalProps = {
  reference: ReferenceItem;
  projects: Project[];
  onClose: () => void;
};

type TargetTab = "new" | "existing";

const MODES: {
  id: PreprocessMode;
  title: string;
  desc: string;
  recommended?: boolean;
}[] = [
  {
    id: "empty",
    title: "Kosongkan Objek di Dalam Booth",
    desc: "Pertahankan perspektif asli, hapus furnitur, produk, orang & properti.",
  },
  {
    id: "front",
    title: "Tampak Depan Kosong",
    desc: "Ubah referensi menjadi front-view lurus yang bersih dalam sekali jalan.",
  },
  {
    id: "both",
    title: "Keduanya Berurutan",
    desc: "Kosongkan booth lalu susun tampak depan. Hasil paling bersih.",
    recommended: true,
  },
];

/** Modal target project + mode preprocessing sebelum masuk studio kanvas. */
export function PreprocessModal({ reference, projects, onClose }: PreprocessModalProps) {
  const router = useRouter();
  const [tab, setTab] = useState<TargetTab>(projects.length > 0 ? "existing" : "new");
  const [projectName, setProjectName] = useState("");
  const [preset, setPreset] = useState<string>("3x3");
  const [customOpen, setCustomOpen] = useState(false);
  const [dims, setDims] = useState({ w: "300", l: "300", h: "250" });
  const [selectedProjectId, setSelectedProjectId] = useState(
    projects.length > 0 ? projects[0].id : "",
  );
  const [mode, setMode] = useState<PreprocessMode>("both");
  const [phase, setPhase] = useState<"idle" | "working" | "error">("idle");
  const [statusLine, setStatusLine] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && phase !== "working") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = "";
    };
  }, [onClose, phase]);

  const selectedProject = projects.find((p) => p.id === selectedProjectId) ?? null;
  const willReplaceCanvas = Boolean(selectedProject?.base_canvas_url);

  async function handleProcess() {
    setError(null);
    setPhase("working");
    try {
      let projectId = selectedProjectId;
      if (tab === "new") {
        const title = projectName.trim() || `Booth ${reference.caption_text || "baru"}`.slice(0, 60);
        setStatusLine("Membuat project baru…");
        const body: Record<string, unknown> = { title };
        if (customOpen) {
          body.booth_width_cm = Math.max(50, Number(dims.w) || 300);
          body.booth_length_cm = Math.max(50, Number(dims.l) || 300);
          body.booth_height_cm = Math.max(100, Number(dims.h) || 250);
        } else {
          body.preset = preset;
        }
        const created = await apiPostJson<Project>("/projects", body);
        projectId = created.id;
      }
      if (!projectId) throw new Error("Pilih project tujuan terlebih dahulu.");
      setStatusLine(
        mode === "empty"
          ? "Mengosongkan isi booth (30–75 detik)…"
          : mode === "front"
            ? "Menyusun tampak depan (30–75 detik)…"
            : "Tahap 1/2 mengosongkan isi, lalu susun tampak depan (60–150 detik)…",
      );
      const detail = await applyReference(projectId, reference.id, mode);
      if (detail.meta_ai_status === "failed" || detail.meta_ai_status === "skipped_no_key") {
        throw new Error(
          detail.meta_ai_warning || "Pemrosesan referensi gagal. Silakan coba lagi.",
        );
      }
      router.push(`/projects/${projectId}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Pemrosesan gagal. Silakan coba lagi.");
      setPhase("error");
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center sm:items-center sm:p-4">
      <div aria-hidden="true" onClick={phase === "working" ? undefined : onClose} className="absolute inset-0 bg-black/70 backdrop-blur-[2px]" />
      <div
        role="dialog"
        aria-label="Proses referensi ke studio"
        className="relative max-h-[92vh] w-full max-w-lg overflow-y-auto rounded-t-3xl border border-white/10 bg-[#0B0E18] p-5 sm:rounded-3xl sm:p-6"
      >
        <div className="flex items-start justify-between gap-3">
          <h2 className="text-base font-bold text-slate-50">Proses Referensi ke Studio</h2>
          <button
            type="button"
            onClick={onClose}
            disabled={phase === "working"}
            aria-label="Tutup"
            className="rounded-lg border border-white/10 px-2.5 py-1.5 text-xs text-slate-300 transition hover:border-white/25 disabled:opacity-40"
          >
            ✕
          </button>
        </div>

        <div className="mt-3 flex items-center gap-3 rounded-2xl border border-white/10 bg-white/[0.02] p-3">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={reference.thumbnail_url || reference.image_url}
            alt={reference.caption_text || "Referensi booth"}
            loading="lazy"
            decoding="async"
            className="h-16 w-20 shrink-0 rounded-xl border border-white/10 object-cover"
          />
          <div className="min-w-0">
            <p className="truncate text-xs font-semibold text-slate-100">
              {reference.caption_text || reference.category_slug}
            </p>
            <p className="mt-0.5 font-mono text-[9px] uppercase tracking-widest text-slate-500">
              {reference.primary_style_slug || reference.category_slug}
            </p>
          </div>
        </div>

        <p className="mt-4 text-[11px] font-bold uppercase tracking-widest text-slate-400">
          A. Target Project
        </p>
        <div className="mt-2 grid grid-cols-2 gap-2">
          <button
            type="button"
            onClick={() => setTab("new")}
            aria-pressed={tab === "new"}
            className={`rounded-xl border px-3 py-2.5 text-[11px] font-bold transition ${
              tab === "new"
                ? "border-cyan-300/60 bg-cyan-400/10 text-cyan-100"
                : "border-white/10 text-slate-300 hover:border-white/25"
            }`}
          >
            Buat Project Baru
          </button>
          <button
            type="button"
            onClick={() => setTab("existing")}
            disabled={projects.length === 0}
            aria-pressed={tab === "existing"}
            className={`rounded-xl border px-3 py-2.5 text-[11px] font-bold transition disabled:cursor-not-allowed disabled:opacity-40 ${
              tab === "existing"
                ? "border-cyan-300/60 bg-cyan-400/10 text-cyan-100"
                : "border-white/10 text-slate-300 hover:border-white/25"
            }`}
          >
            Lanjutkan yang Ada
          </button>
        </div>

        {tab === "new" ? (
          <div className="mt-3 flex flex-col gap-2">
            <input
              type="text"
              value={projectName}
              onChange={(event) => setProjectName(event.target.value)}
              placeholder="Nama project (opsional)"
              maxLength={120}
              className="w-full rounded-xl border border-white/10 bg-[#070912] px-3 py-2.5 text-sm text-slate-100 placeholder:text-slate-600 outline-none transition focus:border-cyan-300/60"
            />
            <div className="flex flex-wrap gap-1.5">
              {BOOTH_PRESETS.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => {
                    setPreset(item.key);
                    setCustomOpen(false);
                  }}
                  aria-pressed={!customOpen && preset === item.key}
                  className={`rounded-full px-3 py-1.5 text-[11px] font-semibold transition ${
                    !customOpen && preset === item.key
                      ? "bg-cyan-400/15 text-cyan-100 ring-1 ring-inset ring-cyan-300/50"
                      : "border border-white/10 text-slate-300 hover:border-white/25"
                  }`}
                >
                  {item.label} · {item.dims}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => setCustomOpen((prev) => !prev)}
              aria-expanded={customOpen}
              className="text-left text-[11px] font-semibold text-slate-400 hover:text-slate-200"
            >
              {customOpen ? "▾" : "▸"} Ukuran kustom (cm)
            </button>
            {customOpen && (
              <div className="grid grid-cols-3 gap-2">
                {(
                  [
                    ["w", "Lebar"],
                    ["l", "Dalam"],
                    ["h", "Tinggi"],
                  ] as const
                ).map(([key, label]) => (
                  <label key={key} className="flex flex-col gap-1 text-[10px] text-slate-500">
                    {label}
                    <input
                      type="number"
                      inputMode="numeric"
                      value={dims[key]}
                      onChange={(event) =>
                        setDims((prev) => ({ ...prev, [key]: event.target.value }))
                      }
                      className="w-full rounded-xl border border-white/10 bg-[#070912] px-3 py-2 text-sm text-slate-100 outline-none transition focus:border-cyan-300/60"
                    />
                  </label>
                ))}
              </div>
            )}
          </div>
        ) : (
          <div className="mt-3 flex flex-col gap-2">
            <select
              value={selectedProjectId}
              onChange={(event) => setSelectedProjectId(event.target.value)}
              aria-label="Pilih project"
              className="w-full truncate rounded-xl border border-white/10 bg-[#070912] px-3 py-2.5 text-sm text-slate-100 outline-none transition focus:border-cyan-300/60"
            >
              {projects.map((project) => (
                <option key={project.id} value={project.id}>
                  {project.title}
                </option>
              ))}
            </select>
            {willReplaceCanvas && (
              <p className="rounded-xl border border-amber-300/25 bg-amber-400/10 px-3 py-2 text-[11px] leading-relaxed text-amber-100">
                Project ini sudah punya latar kanvas — latar akan diganti dengan hasil
                pemrosesan baru, aset yang terpasang tetap utuh.
              </p>
            )}
          </div>
        )}

        <p className="mt-4 text-[11px] font-bold uppercase tracking-widest text-slate-400">
          B. Mode Pemrosesan Referensi
        </p>
        <div className="mt-2 flex flex-col gap-2">
          {MODES.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setMode(item.id)}
              aria-pressed={mode === item.id}
              className={`rounded-2xl border p-3 text-left transition ${
                mode === item.id
                  ? "border-cyan-300/60 bg-cyan-400/10"
                  : "border-white/10 hover:border-white/25"
              }`}
            >
              <span className="flex items-center gap-2 text-xs font-bold text-slate-100">
                <span
                  aria-hidden="true"
                  className={`inline-block h-3 w-3 rounded-full border ${
                    mode === item.id ? "border-cyan-300 bg-cyan-300" : "border-slate-500"
                  }`}
                />
                {item.title}
                {item.recommended && (
                  <span className="rounded-full bg-emerald-400/15 px-2 py-0.5 text-[9px] font-bold uppercase tracking-wider text-emerald-200">
                    Direkomendasikan
                  </span>
                )}
              </span>
              <span className="mt-1 block text-[11px] leading-relaxed text-slate-400">
                {item.desc}
              </span>
            </button>
          ))}
        </div>

        {phase === "working" && (
          <p className="mt-3 flex items-center gap-2 text-[11px] text-cyan-100">
            <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-cyan-300/30 border-t-cyan-100" />
            {statusLine || "Memproses…"}
          </p>
        )}
        {phase === "error" && error && (
          <p className="mt-3 rounded-xl border border-rose-300/25 bg-rose-400/10 px-3 py-2 text-[11px] leading-relaxed text-rose-100">
            {error}
          </p>
        )}

        <button
          type="button"
          onClick={() => void handleProcess()}
          disabled={phase === "working" || (tab === "existing" && !selectedProjectId)}
          className="mt-4 w-full rounded-2xl bg-sky-500 px-4 py-3 text-sm font-bold text-slate-950 transition hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {phase === "working"
            ? "Memproses…"
            : phase === "error"
              ? "Coba Lagi"
              : "Proses & Buka Studio"}
        </button>
      </div>
    </div>
  );
}
