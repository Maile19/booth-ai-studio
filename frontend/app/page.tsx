import { DiscoveryPortal } from "@/components/DiscoveryPortal";
import { HomeSidebar } from "@/components/HomeSidebar";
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
      <HomeSidebar
        projects={list}
        isAdmin={isAdmin}
        health={
          health
            ? {
                ok,
                text: `${health.service} v${health.version} · db ${health.database.status} · ${health.database.tables} tabel`,
              }
            : null
        }
      />
      <DiscoveryPortal projects={list} />
    </main>
  );
}
