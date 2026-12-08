"use client";

import {
  VIEW_IDS,
  VIEW_LABELS,
  type ViewId,
  type ViewsState,
} from "@/lib/viewport-projection";

type Props = {
  views: ViewsState;
  activeView: ViewId;
  onSelect: (view: ViewId) => void;
  /** Kunci tab saat ada render berjalan. */
  busy?: boolean;
};

function badgeFor(view: ViewId, views: ViewsState): {
  label: string;
  className: string;
} {
  const state = views[view];
  if (state.is_master) {
    return {
      label: "Master",
      className: "bg-sky-400/15 text-sky-200 ring-sky-300/30",
    };
  }
  if (state.status === "rendered") {
    return {
      label: "Rendered",
      className: "bg-emerald-400/15 text-emerald-200 ring-emerald-300/30",
    };
  }
  return {
    label: "Ready",
    className: "bg-slate-400/15 text-slate-300 ring-slate-400/30",
  };
}

/** Bilah 4 tab viewport di atas kanvas (2 kolom di mobile, 4 di sm+). */
export function ViewportTabs({ views, activeView, onSelect, busy = false }: Props) {
  return (
    <div
      role="tablist"
      aria-label="Viewport studio"
      className="grid w-full grid-cols-2 gap-2 sm:grid-cols-4"
    >
      {VIEW_IDS.map((id) => {
        const active = id === activeView;
        const badge = badgeFor(id, views);
        return (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={active}
            disabled={busy}
            onClick={() => onSelect(id)}
            className={`flex min-w-0 flex-col items-center gap-1 rounded-2xl border px-2 py-2 text-[11px] font-semibold transition disabled:cursor-wait disabled:opacity-60 ${
              active
                ? "border-sky-400/60 bg-sky-400/10 text-sky-100"
                : "border-slate-800 bg-slate-950/60 text-slate-300 hover:border-slate-600"
            }`}
          >
            <span className="truncate">{VIEW_LABELS[id]}</span>
            <span
              className={`whitespace-nowrap rounded-full px-2 py-px text-[9px] font-bold uppercase tracking-wider ring-1 ring-inset ${badge.className}`}
            >
              {badge.label}
            </span>
          </button>
        );
      })}
    </div>
  );
}
