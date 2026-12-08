"use client";

import MetallicButton from "@/components/ui/button-metallic";
import {
  VIEW_LABELS,
  orderedRenderedViews,
  type ViewId,
  type ViewsState,
} from "@/lib/viewport-projection";

type Props = {
  view: ViewId;
  views: ViewsState;
  prompt: string;
  onPromptChange: (value: string) => void;
  onRender: () => void;
  rendering: boolean;
  error: string | null;
};

/** Panel "Ready to Render" untuk viewport yang belum di-render. */
export function ReadyToRenderPanel({
  view,
  views,
  prompt,
  onPromptChange,
  onRender,
  rendering,
  error,
}: Props) {
  const refs = orderedRenderedViews(views);
  return (
    <div className="mx-auto flex w-full flex-col gap-3 rounded-3xl border border-dashed border-slate-700 bg-slate-950/70 p-5">
      <div>
        <p className="text-sm font-semibold text-slate-100">
          {VIEW_LABELS[view]} — Siap di-render
        </p>
        <p className="mt-1 text-[11px] leading-relaxed text-slate-400">
          {refs.length > 0 ? (
            <>
              Menggunakan referensi dari:{" "}
              <span className="font-semibold text-slate-200">
                {refs.map((id) => VIEW_LABELS[id]).join(" → ")}
              </span>
              . AI menjaga arsitektur, material, dan pencahayaan antar sudut.
            </>
          ) : (
            "Belum ada view ter-render. Terapkan referensi terlebih dahulu agar ada acuan visual."
          )}
        </p>
      </div>
      <label className="flex flex-col gap-1.5">
        <span className="text-[11px] font-medium uppercase tracking-wide text-slate-300">
          Prompt kustom (opsional)
        </span>
        <textarea
          value={prompt}
          rows={3}
          maxLength={2000}
          disabled={rendering}
          onChange={(e) => onPromptChange(e.target.value)}
          placeholder="Contoh: pencahayaan lebih hangat, lantai kayu muda…"
          className="w-full resize-y rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 outline-none placeholder:text-slate-600 focus:border-sky-600 disabled:opacity-60"
        />
      </label>
      {error && (
        <p className="rounded-xl border border-red-900/60 bg-red-950/40 px-3 py-2 text-[11px] leading-relaxed text-red-200">
          {error}
        </p>
      )}
      <div>
        <MetallicButton
          type="button"
          size="sm"
          disabled={rendering || refs.length === 0}
          onClick={onRender}
          className={rendering ? "animate-pulse" : undefined}
        >
          {rendering ? "Merender…" : "Render View Ini"}
        </MetallicButton>
      </div>
    </div>
  );
}
