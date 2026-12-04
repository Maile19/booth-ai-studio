"use client";

import React from "react";

import { LIGHTING_PRESETS } from "@/lib/canvas";

export type LightingValues = {
  lighting_preset: string;
  light_intensity: number;
  light_warmth: number;
  light_ambience: number;
};

type Props = {
  values: LightingValues;
  onChange: (next: LightingValues) => void;
  onPresetChange: (preset: string) => void;
  status?: "idle" | "saving" | "saved" | "error";
};

const PRESET_OPTIONS = [
  { value: "expo_daylight", label: "Expo Daylight" },
  { value: "warm_boutique", label: "Warm Boutique" },
  { value: "dramatic_spotlight", label: "Dramatic Spotlight" },
  { value: "neon_futuristic", label: "Neon Futuristic" },
] as const;

export function LightingPanel({ values, onChange, onPresetChange, status = "idle" }: Props) {
  const presetExists = LIGHTING_PRESETS.some((p) => p.value === values.lighting_preset);
  const activePreset = presetExists ? values.lighting_preset : "expo_bright";

  const set = (patch: Partial<LightingValues>) => {
    onChange({ ...values, ...patch });
  };

  return (
    <div className="flex flex-col gap-2 rounded-xl border border-slate-800 bg-slate-900/40 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-[11px] uppercase tracking-widest text-slate-400">
          Live Lighting &amp; Ambience
        </span>
        <span
          className={
            status === "saving"
              ? "text-[10px] text-amber-300"
              : status === "saved"
                ? "text-[10px] text-emerald-300"
                : status === "error"
                  ? "text-[10px] text-red-300"
                  : "text-[10px] text-slate-500"
          }
        >
          {status === "saving"
            ? "Menyimpan…"
            : status === "saved"
              ? "Tersimpan"
              : status === "error"
                ? "Gagal menyimpan"
                : "Siap"}
        </span>
      </div>

      <div className="flex flex-wrap gap-1.5">
        {PRESET_OPTIONS.map((p) => (
          <button
            key={p.value}
            type="button"
            onClick={() => onPresetChange(p.value)}
            className={
              activePreset === p.value
                ? "rounded-lg border-sky-500 bg-sky-500/15 px-2 py-1 text-[10px] font-semibold text-sky-200"
                : "rounded-lg border-slate-700 px-2 py-1 text-[10px] text-slate-300 hover:border-slate-500"
            }
          >
            {p.label}
          </button>
        ))}
        {!presetExists && (
          <span className="text-[10px] text-slate-500" title="Preset lama dari proyek">
            lama: {values.lighting_preset}
          </span>
        )}
      </div>

      <div className="grid gap-1.5">
        <label className="flex items-center justify-between text-[10px] text-slate-300">
          <span>Intensity</span>
          <span className="font-mono text-slate-400">{values.light_intensity.toFixed(2)}</span>
        </label>
        <input
          type="range"
          min={0}
          max={2}
          step={0.05}
          value={values.light_intensity}
          onChange={(e) => set({ light_intensity: Number(e.target.value) })}
          className="w-full accent-sky-500"
        />
        <label className="flex items-center justify-between text-[10px] text-slate-300">
          <span>Warmth</span>
          <span className="font-mono text-slate-400">{values.light_warmth.toFixed(2)}</span>
        </label>
        <input
          type="range"
          min={0}
          max={1}
          step={0.05}
          value={values.light_warmth}
          onChange={(e) => set({ light_warmth: Number(e.target.value) })}
          className="w-full accent-amber-500"
        />
        <label className="flex items-center justify-between text-[10px] text-slate-300">
          <span>Ambience</span>
          <span className="font-mono text-slate-400">{values.light_ambience.toFixed(2)}</span>
        </label>
        <input
          type="range"
          min={0}
          max={1}
          step={0.05}
          value={values.light_ambience}
          onChange={(e) => set({ light_ambience: Number(e.target.value) })}
          className="w-full accent-violet-500"
        />
      </div>
    </div>
  );
}
