"use client";

import Link from "next/link";
import { useRef, useState, type KeyboardEvent, type MouseEvent } from "react";

import { apiDelete, type Project } from "@/lib/api";

export function ProjectCards({ projects }: { projects: Project[] }) {
  const [items, setItems] = useState<Project[]>(projects);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const busy = useRef<string | null>(null);

  async function handleDelete(
    event: MouseEvent | KeyboardEvent,
    project: Project,
  ): Promise<void> {
    event.preventDefault();
    event.stopPropagation();
    if (busy.current) return;
    if (!window.confirm(`Hapus project "${project.title}"? Tindakan ini tidak dapat dibatalkan.`)) {
      return;
    }
    busy.current = project.id;
    setDeletingId(project.id);
    setError(null);
    try {
      await apiDelete(`/projects/${project.id}`);
      setItems((prev) => prev.filter((item) => item.id !== project.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Gagal menghapus project");
    } finally {
      busy.current = null;
      setDeletingId(null);
    }
  }

  if (items.length === 0) {
    return (
      <p className="rounded-xl border border-dashed border-slate-800 px-4 py-12 text-center text-xs text-slate-600">
        Belum ada project. Mulai dengan menentukan ukuran booth.
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      {error && <p className="text-xs text-red-300">{error}</p>}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {items.map((p) => (
          <div
            key={p.id}
            className="relative flex flex-col rounded-2xl border border-slate-800 bg-slate-900/40 transition hover:border-sky-700 hover:bg-slate-900/70"
          >
            <Link href={`/projects/${p.id}`} className="flex flex-col gap-2 p-5">
              <div className="flex items-start justify-between gap-2 pr-14">
                <h3 className="truncate text-sm font-medium">{p.title}</h3>
                <span className="shrink-0 rounded-full bg-slate-800 px-2 py-0.5 text-[10px] uppercase tracking-wider text-slate-400">
                  {p.booth_type}
                </span>
              </div>
              <p className="font-mono text-[11px] text-slate-500">
                {p.booth_width_cm} × {p.booth_length_cm} × {p.booth_height_cm} cm
              </p>
              <p className="font-mono text-[10px] text-slate-600">
                {((p.booth_width_cm / 100) * (p.booth_length_cm / 100)).toFixed(1)} m² ·{" "}
                {p.lighting_preset}
              </p>
            </Link>
            <button
              type="button"
              aria-label={`Hapus project ${p.title}`}
              disabled={deletingId === p.id}
              onClick={(event) => void handleDelete(event, p)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") void handleDelete(event, p);
              }}
              className="absolute right-3 top-3 rounded-lg border border-slate-700 bg-slate-950/70 px-2 py-1 text-[10px] font-semibold text-slate-300 transition hover:border-rose-400/60 hover:text-rose-200 disabled:opacity-50"
            >
              {deletingId === p.id ? "…" : "Hapus"}
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
