"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { LogoutButton } from "@/components/LogoutButton";
import { ProjectCards } from "@/components/ProjectCards";
import type { Project } from "@/lib/api";

type HealthBadge = {
  ok: boolean;
  text: string;
} | null;

type HomeSidebarProps = {
  projects: Project[];
  isAdmin: boolean;
  health: HealthBadge;
};

const INFO_CARDS: { title: string; body: string; tag: string }[] = [
  {
    title: "Skema database",
    body: "8 tabel + migrasi Alembic, SQLite WAL",
    tag: "Selesai",
  },
  {
    title: "Setup booth & aset",
    body: "Dimensi cm, preset 3×3 / 3×6 / 6×6 / custom, upload + dimensi wajib",
    tag: "Selesai",
  },
  {
    title: "Kanvas presisi",
    body: "Editor react-konva aktif (drag, micro-nudge, layer, lock, ekspor 3 peta)",
    tag: "Aktif",
  },
];

/** Sidebar geser hal homepage: rail tertutup default, drawer geser saat dibuka. */
export function HomeSidebar({ projects, isAdmin, health }: HomeSidebarProps) {
  const [open, setOpen] = useState(false);
  const [infoOpen, setInfoOpen] = useState(false);

  const close = useCallback(() => setOpen(false), []);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open ]);

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label="Buka menu navigasi"
        className="fixed left-3 top-3 z-40 inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-900/90 px-3 py-2 text-xs font-medium text-slate-200 shadow-lg backdrop-blur transition hover:border-cyan-400/50 hover:text-white sm:left-4 sm:top-4"
      >
        <span aria-hidden="true">☰</span>
        <span className="notranslate font-mono text-[10px] text-slate-400" translate="no">
          Project ({projects.length})
        </span>
      </button>

      {open && (
        <div className="fixed inset-0 z-50">
          <div
            aria-hidden="true"
            onClick={close}
            className="absolute inset-0 bg-black/60 backdrop-blur-[2px]"
          />
          <aside
            role="dialog"
            aria-label="Menu navigasi utama"
            className="absolute inset-y-0 left-0 flex w-[86vw] max-w-xs flex-col gap-5 overflow-y-auto border-r border-white/10 bg-[#070912] p-5"
          >
            <div className="flex items-center justify-between gap-2">
              <p className="font-mono text-[10px] uppercase tracking-[0.25em] text-cyan-200/80">
                Booth AI Studio
              </p>
              <button
                type="button"
                onClick={close}
                aria-label="Tutup menu navigasi"
                className="rounded-lg border border-white/10 px-2.5 py-1.5 text-xs text-slate-300 transition hover:border-white/25 hover:text-white"
              >
                ✕
              </button>
            </div>

            <nav className="flex flex-col gap-2">
              <Link
                href="/projects/new"
                onClick={close}
                className="rounded-xl bg-sky-500 px-4 py-2.5 text-center text-sm font-medium text-slate-950 transition hover:bg-sky-400"
              >
                Buat Project Booth
              </Link>
              {isAdmin && (
                <Link
                  href="/admin"
                  onClick={close}
                  className="rounded-xl border border-slate-700 bg-slate-900/60 px-4 py-2.5 text-center text-sm font-medium text-slate-200 transition hover:border-cyan-400/50 hover:text-white"
                >
                  Dasbor Admin
                </Link>
              )}
              <LogoutButton />
              <span className="flex items-center gap-2 text-xs text-slate-500">
                <span
                  className={`h-2 w-2 rounded-full ${health?.ok ? "bg-emerald-400" : "bg-red-500"}`}
                />
                {health ? health.text : "backend tidak terjangkau"}
              </span>
            </nav>

            <section className="flex min-h-0 flex-1 flex-col gap-3">
              <h2 className="text-sm font-medium uppercase tracking-wider text-slate-400">
                Project ({projects.length})
              </h2>
              <div className="min-h-0 flex-1 overflow-y-auto pr-1">
                <ProjectCards projects={projects} />
              </div>
            </section>

            <section className="rounded-2xl border border-white/10">
              <button
                type="button"
                onClick={() => setInfoOpen((prev) => !prev)}
                aria-expanded={infoOpen}
                className="flex w-full items-center justify-between px-4 py-3 text-left text-xs font-semibold text-slate-300"
              >
                <span>Info sistem</span>
                <span aria-hidden="true">{infoOpen ? "▾" : "▸"}</span>
              </button>
              {infoOpen && (
                <div className="flex flex-col gap-2 px-4 pb-4">
                  {INFO_CARDS.map((card) => (
                    <div
                      key={card.title}
                      className="rounded-xl border border-slate-800 bg-slate-900/40 p-3"
                    >
                      <div className="mb-1 flex items-center justify-between gap-2">
                        <h3 className="text-xs font-medium text-slate-200">{card.title}</h3>
                        <span className="rounded-full bg-emerald-500/10 px-2 py-0.5 text-[9px] uppercase tracking-wider text-emerald-300">
                          {card.tag}
                        </span>
                      </div>
                      <p className="text-[11px] leading-relaxed text-slate-400">{card.body}</p>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </aside>
        </div>
      )}
    </>
  );
}
