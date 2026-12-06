import Link from "next/link";

import { LogoutButton } from "@/components/LogoutButton";
import { ProjectCards } from "@/components/ProjectCards";
import { serverGet } from "@/lib/server-api";
import type { Project } from "@/lib/api";

export const dynamic = "force-dynamic";

type Health = {
  status: string;
  service: string;
  version: string;
  environment: string;
  database: { status: string; tables: number | null };
};

type CurrentUser = {
  email: string;
  role: string;
};

export default async function Home() {
  const [healthResult, projectsResult, meResult] = await Promise.all([
    serverGet<Health>("/health"),
    serverGet<Project[]>("/projects"),
    serverGet<CurrentUser>("/auth/me"),
  ]);

  const health = healthResult.ok ? healthResult.data : null;
  const list = projectsResult.ok ? projectsResult.data : [];
  const ok = health?.status === "ok";
  const isAdmin = meResult.ok && meResult.data?.role === "admin";

  return (
    <main className="min-h-screen bg-slate-950 text-slate-100">
      <div className="mx-auto flex max-w-6xl flex-col gap-10 px-6 py-14">
        <header className="flex flex-col gap-4">
          <span className="w-fit rounded-full border border-slate-700 px-3 py-1 text-xs uppercase tracking-widest text-slate-400">
            Booth Canvas · Precision Layout &amp; AI Studio
          </span>
          <h1 className="text-4xl font-semibold tracking-tight">
            Virtual Exhibition Booth{" "}
            <span className="text-slate-500">Designer &amp; AI Studio</span>
          </h1>
          <p className="max-w-2xl text-sm leading-relaxed text-slate-400">
            Tata letak booth dengan skala nyata (cm), lalu AI eksternal menyatukan pencahayaan,
            bayangan, dan material menjadi render PNG. Semua inferensi berjalan di GPU eksternal —
            VPS ini hanya mengorkestrasi.
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <Link
              href="/projects/new"
              className="rounded-xl bg-sky-500 px-5 py-2.5 text-sm font-medium text-slate-950 transition hover:bg-sky-400"
            >
              Buat project booth
            </Link>
            {isAdmin && (
              <Link
                href="/admin"
                className="rounded-xl border border-slate-700 bg-slate-900/60 px-4 py-2.5 text-sm font-medium text-slate-200 transition hover:border-cyan-400/50 hover:text-white"
              >
                Dasbor Admin
              </Link>
            )}
            <LogoutButton />
            <span className="flex items-center gap-2 text-xs text-slate-500">
              <span className={`h-2 w-2 rounded-full ${ok ? "bg-emerald-400" : "bg-red-500"}`} />
              {health
                ? `${health.service} v${health.version} · db ${health.database.status} · ${health.database.tables} tabel`
                : "backend tidak terjangkau"}
            </span>
          </div>
        </header>

        <section className="flex flex-col gap-4">
          <h2 className="text-sm font-medium uppercase tracking-wider text-slate-400">
            Project ({list.length})
          </h2>

          <ProjectCards projects={list} />
        </section>

        <section className="grid gap-4 sm:grid-cols-3">
          {[
            ["Skema database", "8 tabel + migrasi Alembic, SQLite WAL", "Selesai"],
            [
              "Setup booth & aset",
              "Dimensi cm, preset 3×3 / 3×6 / 6×6 / custom, upload + dimensi wajib",
              "Selesai",
            ],
            [
              "Kanvas presisi",
              "Editor react-konva aktif (drag, micro-nudge, layer, lock, ekspor 3 peta)",
              "Aktif",
            ],
          ].map(([title, body, tag]) => (
            <div key={title} className="rounded-xl border border-slate-800 bg-slate-900/40 p-4">
              <div className="mb-2 flex items-center justify-between">
                <h3 className="text-sm font-medium">{title}</h3>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] uppercase tracking-wider ${
                    tag === "Selesai" || tag === "Aktif"
                      ? "bg-emerald-500/10 text-emerald-300"
                      : "bg-amber-500/10 text-amber-300"
                  }`}
                >
                  {tag}
                </span>
              </div>
              <p className="text-xs leading-relaxed text-slate-400">{body}</p>
            </div>
          ))}
        </section>
      </div>
    </main>
  );
}
