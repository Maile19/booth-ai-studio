"use client";

import MetallicButton from "@/components/ui/button-metallic";
import { VIEW_LABELS, type ViewId } from "@/lib/viewport-projection";

type Props = {
  view: ViewId;
  prompt: string;
  onPromptChange: (value: string) => void;
  onRender: () => void;
  rendering: boolean;
  error: string | null;
  /** True bila view ini adalah master (re-render ikut menyegarkan base). */
  isMaster: boolean;
};

/** Strip kompak render ulang di bawah stage yang sudah ter-render. */
export function ViewRenderControls({
  view,
  prompt,
  onPromptChange,
  onRender,
  rendering,
  error,
  isMaster,
}: Props) {
  return (
    <div className="flex w-full flex-col gap-2 rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="whitespace-nowrap text-[11px] font-semibold text-slate-300">
          {VIEW_LABELS[view]}
          {isMaster ? " · Master" : ""}
        </span>
        <input
          type="text"
          value={prompt}
          maxLength={2000}
          disabled={rendering}
          onChange={(e) => onPromptChange(e.target.value)}
          placeholder="Prompt kustom re-render (opsional)…"
          aria-label={`Prompt kustom ${VIEW_LABELS[view]}`}
          className="min-w-0 flex-1 rounded-xl border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100 outline-none placeholder:text-slate-600 focus:border-sky-600 disabled:opacity-60"
        />
        <MetallicButton
          type="button"
          size="sm"
          disabled={rendering}
          onClick={onRender}
          className={`shrink-0 whitespace-nowrap ${rendering ? "animate-pulse" : ""}`}
        >
          {rendering ? "Merender…" : "Render Ulang"}
        </MetallicButton>
      </div>
      {error && (
        <p className="rounded-xl border border-red-900/60 bg-red-950/40 px-3 py-2 text-[11px] leading-relaxed text-red-200">
          {error}
        </p>
      )}
    </div>
  );
}
