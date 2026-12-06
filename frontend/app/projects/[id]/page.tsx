import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import CanvasWorkspace from "@/components/canvas/CanvasWorkspace";
import ProjectWorkspace from "@/components/ProjectWorkspace";
import { serverGet } from "@/lib/server-api";
import type { Asset, Placement, ProjectDetail } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function ProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const [projectResult, assetsResult, placementsResult] = await Promise.all([
    serverGet<ProjectDetail>(`/projects/${id}`),
    serverGet<Asset[]>("/assets"),
    serverGet<Placement[]>(`/projects/${id}/placements`),
  ]);

  if (!projectResult.ok) {
    // 401 = belum login; jangan disamakan dengan project yang tidak ada.
    if (projectResult.status === 401) redirect("/login");
    notFound();
  }

  const project = projectResult.data;
  const assets = assetsResult.ok ? assetsResult.data : [];
  const placements = placementsResult.ok ? placementsResult.data : [];

  return (
    <>
      <div className="mx-auto max-w-6xl px-6 pt-10">
        <Link
          href="/"
          className="text-xs uppercase tracking-widest text-slate-500 hover:text-slate-300"
        >
          ← Semua project
        </Link>
      </div>
      <CanvasWorkspace
        project={project}
        assets={assets}
        initialPlacements={placements}
      />
      <ProjectWorkspace project={project} initialAssets={assets} />
    </>
  );
}
