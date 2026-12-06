import Link from "next/link";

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

export default async function Home() {
  const [healthResult, projectsResult] = await Promise.all([
    serverGet<Health>("/health"),
    serverGet<Project[]>("/projects"),
  ]);

  const health = healthResult.ok ? healthResult.data : null;
  const list = projectsResult.ok ? projectsResult.data : [];
  const ok = health?.status === "ok";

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

          {list.length === 0 ? (
            <p className="rounded-xl border border-dashed border-slate-800 px-4 py-12 text-center text-xs text-slate-600">
              Belum ada project. Mulai dengan menentukan ukuran booth.
            </p>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {list.map((p) => (
                <Link
                  key={p.id}
                  href={`/projects/${p.id}`}
                  className="flex flex-col gap-2 rounded-2xl border border-slate-800 bg-slate-900/40 p-5 transition hover:border-sky-700 hover:bg-slate-900/70"
                >
                  <div className="flex items-start justify-between gap-2">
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
              ))}
            </div>
          )}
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
