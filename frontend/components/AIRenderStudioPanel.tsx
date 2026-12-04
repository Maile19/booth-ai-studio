"use client";

import { useEffect, useRef, useState } from "react";
import { apiGet, apiPostForm, apiPostJson } from "@/lib/api";
import { dataUrlToBlob, downloadUrl, type ExportMaps } from "@/lib/canvas-export";

export type RenderJob = {
  id: string;
  project_id: string;
  prompt_raw: string;
  prompt_hermes_enhanced: string | null;
  strictness_level: number;
  composite_url: string | null;
  status: "queued" | "processing" | "completed" | "done" | "failed";
  output_png_url: string | null;
  error_message: string | null;
  render_time_ms: number | null;
  provider?: string | null;
  fallback_reason?: string | null;
  created_at: string;
  mode: string;
};

const POLL_MS = 1500;
const MAX_POLLS = 120; // ± 3 menit, lalu berhenti dengan pesan timeout

/** Backend lama mengembalikan "done"; UI memakai "completed" secara konsisten. */
const normalizeJob = (job: RenderJob): RenderJob =>
  job.status === "done" ? { ...job, status: "completed" } : job;

type Props = {
  projectId: string;
  lightingPreset: string;
  onLightingPresetChange: (preset: string) => void;
  onExportMaps: () => Promise<ExportMaps>;
};

const LIGHTING_OPTIONS = [
  { value: "expo_bright", label: "Expo Bright (5500K Studio)" },
  { value: "warm_gallery", label: "Warm Gallery (3200K Tungsten)" },
  { value: "tech_neon", label: "Tech Neon (Cyber Blue/Magenta)" },
  { value: "daylight_atrium", label: "Daylight Atrium (Natural Rays)" },
];

export function AIRenderStudioPanel({
  projectId,
  lightingPreset,
  onLightingPresetChange,
  onExportMaps,
}: Props) {
  const [promptRaw, setPromptRaw] = useState(
    "Futuristic tech exhibition booth with glossy surfaces, LED accent lighting, and interactive display counter",
  );
  const [promptEnhanced, setPromptEnhanced] = useState("");
  const [negativePrompt, setNegativePrompt] = useState("");
  const [strictness, setStrictness] = useState(0.85);
  const [modeBadge, setModeBadge] = useState<string | null>(null);

  const [enhancing, setEnhancing] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [currentJob, setCurrentJob] = useState<RenderJob | null>(null);
  const [history, setHistory] = useState<RenderJob[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [compositePreview, setCompositePreview] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);

  // polling terbatas + bersih saat unmount
  const pollTimer = useRef<ReturnType<typeof setInterval> | null>(null);
  const pollAttempts = useRef(0);

  useEffect(() => {
    return () => {
      if (pollTimer.current) clearInterval(pollTimer.current);
      pollTimer.current = null;
    };
  }, []);

  // Load history on mount
  useEffect(() => {
    loadHistory();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  async function loadHistory() {
    try {
      const jobs = (await apiGet<RenderJob[]>(`/projects/${projectId}/render-jobs`)).map(normalizeJob);
      setHistory(jobs);
      if (jobs.length > 0 && jobs[0].status === "completed") {
        setCurrentJob(jobs[0]);
      }
    } catch {
      /* ignore */
    }
  }

  async function handleEnhance() {
    if (!promptRaw.trim()) return;
    setEnhancing(true);
    setError(null);
    setInfo(null);
    try {
      const res = await apiPostJson<{
        prompt_enhanced: string;
        negative_prompt: string;
        mode: string;
        fallback_reason?: string | null;
      }>("/ai/enhance-prompt", {
        project_id: projectId,
        prompt_raw: promptRaw,
        lighting_preset: lightingPreset,
      });
      // Isi ke field editor yang MUNGKIN DIUBAI pengguna (bukan read-only)
      setPromptEnhanced(res.prompt_enhanced);
      setNegativePrompt(res.negative_prompt);
      setModeBadge(res.mode);
      if (res.fallback_reason) {
        setInfo(`Enhancer berjalan dengan fallback: ${res.fallback_reason}`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Gagal enhance prompt");
    } finally {
      setEnhancing(false);
    }
  }

  async function handleDownload() {
    if (!currentJob?.output_png_url) return;
    setDownloading(true);
    setError(null);
    try {
      // Mendukung data: (fallback) maupun URL http(s)/storage via fetch → Blob
      await downloadUrl(currentJob.output_png_url, `render_${currentJob.id}.png`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Gagal mengunduh PNG");
    } finally {
      setDownloading(false);
    }
  }

  async function handleGenerate() {
    setGenerating(true);
    setError(null);
    setInfo(null);
    try {
      // 1. Export maps from Konva stage
      const maps = await onExportMaps();
      setCompositePreview(maps.composite);

      // 2. Prepare FormData
      const formData = new FormData();
      formData.append("composite", dataUrlToBlob(maps.composite), "composite.png");
      formData.append("protection_mask", dataUrlToBlob(maps.mask), "protection_mask.png");
      formData.append("layout_guide", dataUrlToBlob(maps.layout), "layout_guide.png");
      formData.append("prompt_raw", promptRaw);
      if (promptEnhanced) formData.append("prompt_enhanced", promptEnhanced);
      formData.append("strictness_level", String(strictness));
      formData.append("lighting_preset", lightingPreset);

      // 3. Post to backend render endpoint
      const accepted = await apiPostForm<{ job_id: string; status: string; mode: string }>(
        `/projects/${projectId}/render`,
        formData,
      );

      setModeBadge(accepted.mode);

      // 4. Poll sampai terminal (completed/failed) — batas MAX_POLLS, bersih saat unmount
      const jobId = accepted.job_id;
      if (pollTimer.current) clearInterval(pollTimer.current);
      pollAttempts.current = 0;
      pollTimer.current = setInterval(async () => {
        pollAttempts.current += 1;
        try {
          const job = normalizeJob(await apiGet<RenderJob>(`/render-jobs/${jobId}`));
          setCurrentJob(job);

          if (job.status === "completed" || job.status === "failed") {
            if (pollTimer.current) clearInterval(pollTimer.current);
            pollTimer.current = null;
            setGenerating(false);
            loadHistory();
            if (job.status === "failed") {
              setError(job.error_message ?? "Render gagal.");
            } else if (job.fallback_reason) {
              setInfo(`Render selesai dengan fallback: ${job.fallback_reason}`);
            }
          } else if (pollAttempts.current >= MAX_POLLS) {
            if (pollTimer.current) clearInterval(pollTimer.current);
            pollTimer.current = null;
            setGenerating(false);
            setError(`Timeout menunggu render (maks ${MAX_POLLS} polling). Silakan coba lagi.`);
          }
        } catch (err) {
          if (pollTimer.current) clearInterval(pollTimer.current);
          pollTimer.current = null;
          setGenerating(false);
          setError(`Gagal memantau status render: ${err instanceof Error ? err.message : "unknown"}`);
        }
      }, POLL_MS);
    } catch (err) {
      if (pollTimer.current) clearInterval(pollTimer.current);
      pollTimer.current = null;
      setGenerating(false);
      setError(err instanceof Error ? err.message : "Gagal memulai render");
    }
  }

  return (
    <div className="flex flex-col gap-5 rounded-2xl border border-slate-800 bg-slate-900/60 p-5 text-slate-200">
      <div className="flex items-center justify-between border-b border-slate-800 pb-3">
        <div className="flex items-center gap-2">
          <span className="text-base font-bold text-sky-400">✨ AI Render Studio</span>
          <span className="rounded bg-sky-500/10 px-2 py-0.5 text-xs font-semibold uppercase text-sky-300 border border-sky-500/20">
            {modeBadge ? `${modeBadge.toUpperCase()} MODE` : "MOCK MODE"}
          </span>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-500/30 bg-red-950/40 p-3 text-xs text-red-300">
          ⚠️ {error}
        </div>
      )}

      {info && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-950/30 p-3 text-xs text-amber-200">
          ⚠️ {info}
        </div>
      )}

      {/* Inputs Form */}
      <div className="flex flex-col gap-4">
        <div>
          <label className="mb-1 block text-xs font-medium text-slate-300">Prompt Desain Booth</label>
          <textarea
            value={promptRaw}
            onChange={(e) => setPromptRaw(e.target.value)}
            rows={2}
            className="w-full rounded-xl border border-slate-700 bg-slate-950 p-2.5 text-xs text-slate-100 placeholder-slate-500 focus:border-sky-500 focus:outline-none"
            placeholder="Deskripsikan konsep booth yang diinginkan..."
          />
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Lighting Preset</label>
            <select
              value={lightingPreset}
              onChange={(e) => onLightingPresetChange(e.target.value)}
              className="w-full rounded-xl border border-slate-700 bg-slate-950 p-2.5 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
            >
              {LIGHTING_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <div className="flex justify-between items-center mb-1">
              <label className="text-xs font-medium text-slate-300">Strict Object Preservation</label>
              <span className="text-xs font-mono text-sky-400">{strictness.toFixed(2)}</span>
            </div>
            <input
              type="range"
              min="0.0"
              max="1.0"
              step="0.05"
              value={strictness}
              onChange={(e) => setStrictness(parseFloat(e.target.value))}
              className="w-full accent-sky-400"
            />
          </div>
        </div>

        {/* Enhance Prompt Section */}
        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between">
            <button
              type="button"
              onClick={handleEnhance}
              disabled={enhancing || !promptRaw.trim()}
              className="rounded-xl border border-sky-600/50 bg-sky-950/40 px-3 py-1.5 text-xs font-semibold text-sky-300 hover:bg-sky-900/50 disabled:opacity-50 transition"
            >
              {enhancing ? "⏳ Enhancing Prompt..." : "⚡ Enhance Prompt (Hermes)"}
            </button>
          </div>

          {promptEnhanced && (
            <div className="rounded-xl border border-slate-700/60 bg-slate-950/80 p-3 text-xs space-y-2">
              <div>
                <span className="font-semibold text-sky-400">Hasil Enhanced Prompt (Hermes):</span>
                <textarea
                  value={promptEnhanced}
                  onChange={(e) => setPromptEnhanced(e.target.value)}
                  rows={3}
                  className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-900 p-2 text-xs text-slate-200 focus:border-sky-500 focus:outline-none"
                />
              </div>
              {negativePrompt && (
                <div>
                  <span className="text-[10px] uppercase font-semibold text-slate-400">Negative Prompt:</span>
                  <p className="text-[11px] text-slate-400 font-mono italic">{negativePrompt}</p>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Generate Render Button */}
        <button
          type="button"
          onClick={handleGenerate}
          disabled={generating}
          className="w-full rounded-xl bg-gradient-to-r from-sky-500 to-blue-600 py-3 text-sm font-bold text-white shadow-lg hover:from-sky-400 hover:to-blue-500 disabled:opacity-50 transition"
        >
          {generating ? "🚀 Memproses Render PNG..." : "🖼️ Generate Final PNG"}
        </button>

        {generating && (
          <div className="flex flex-col items-center gap-2 p-3 rounded-xl border border-sky-500/30 bg-sky-950/30">
            <div className="h-1.5 w-full bg-slate-800 rounded-full overflow-hidden">
              <div className="h-full bg-sky-400 animate-pulse w-3/4 rounded-full" />
            </div>
            <span className="text-xs text-sky-300">Mengolah composite kanvas & pencahayaan... ({currentJob?.status || "queued"})</span>
          </div>
        )}
      </div>

      {/* Preview Before - After */}
      {currentJob && currentJob.status === "completed" && currentJob.output_png_url && (
        <div className="mt-2 flex flex-col gap-3 rounded-2xl border border-slate-800 bg-slate-950 p-4">
          <div className="flex items-center justify-between">
            <h4 className="text-xs font-bold uppercase tracking-wider text-slate-300">Hasil Preview Before – After</h4>
            <div className="flex items-center gap-2">
              <span className="rounded border border-slate-700 px-2 py-0.5 text-[10px] font-mono text-slate-300">
                Provider: {currentJob.provider || currentJob.mode || "—"}
              </span>
              {currentJob.fallback_reason && (
                <span className="rounded border border-amber-500/40 bg-amber-950/40 px-2 py-0.5 text-[10px] font-mono text-amber-300">
                  Fallback: {currentJob.fallback_reason}
                </span>
              )}
              <span className="text-xs font-mono text-emerald-400">
                Waktu Render: {currentJob.render_time_ms ?? 0} ms
              </span>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="flex flex-col gap-1">
              <span className="text-[11px] text-slate-400">Kanvas Composite (Before)</span>
              {compositePreview ? (
                /* eslint-disable-next-line @next/next/no-img-element */
                <img
                  src={compositePreview}
                  alt="Canvas Composite"
                  className="rounded-lg border border-slate-700 bg-slate-900 object-contain w-full h-44"
                />
              ) : (
                <div className="flex items-center justify-center rounded-lg border border-slate-800 h-44 text-xs text-slate-500">
                  Tidak ada preview composite
                </div>
              )}
            </div>

            <div className="flex flex-col gap-1">
              <span className="text-[11px] font-semibold text-sky-400">Hasil AI Render (After)</span>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={currentJob.output_png_url}
                alt="Final AI Render"
                className="rounded-lg border border-sky-500/50 bg-slate-900 object-contain w-full h-44"
              />
            </div>
          </div>

          <div className="flex justify-end mt-2">
            <button
              type="button"
              onClick={handleDownload}
              disabled={downloading}
              className="rounded-xl border border-emerald-500/40 bg-emerald-950/40 px-4 py-2 text-xs font-bold text-emerald-300 hover:bg-emerald-900/50 transition flex items-center gap-2"
            >
              {downloading ? "⏳ Mengunduh..." : "📥 Download PNG (Render Result)"}
            </button>
          </div>
        </div>
      )}

      {/* Riwayat Render */}
      {history.length > 0 && (
        <div className="mt-2 flex flex-col gap-2 border-t border-slate-800 pt-3">
          <h4 className="text-xs font-bold uppercase tracking-wider text-slate-400">Riwayat Render Proyek</h4>
          <div className="flex flex-col gap-2 max-h-48 overflow-y-auto pr-1">
            {history.map((job) => (
              <div
                key={job.id}
                onClick={() => setCurrentJob(job)}
                className={`flex items-center justify-between rounded-xl border p-2 text-xs cursor-pointer transition ${
                  currentJob?.id === job.id
                    ? "border-sky-500 bg-sky-950/30 text-white"
                    : "border-slate-800 bg-slate-950/40 text-slate-400 hover:border-slate-700"
                }`}
              >
                <div className="flex items-center gap-3 overflow-hidden">
                  {job.output_png_url ? (
                    /* eslint-disable-next-line @next/next/no-img-element */
                    <img
                      src={job.output_png_url}
                      alt="Thumbnail"
                      className="w-10 h-10 object-cover rounded border border-slate-700"
                    />
                  ) : (
                    <div className="w-10 h-10 rounded border border-slate-800 bg-slate-900" />
                  )}
                  <div className="flex flex-col truncate">
                    <span className="font-semibold text-slate-200 truncate">{job.prompt_raw}</span>
                    <span className="text-[10px] text-slate-500 font-mono">
                      {new Date(job.created_at).toLocaleTimeString()} · {job.render_time_ms ? `${job.render_time_ms}ms` : job.status}
                    </span>
                  </div>
                </div>

                <span
                  className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                    job.status === "done"
                      ? "bg-emerald-500/10 text-emerald-400"
                      : job.status === "failed"
                      ? "bg-red-500/10 text-red-400"
                      : "bg-amber-500/10 text-amber-400"
                  }`}
                >
                  {job.status.toUpperCase()}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
