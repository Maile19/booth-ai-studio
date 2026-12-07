import { notFound, redirect } from "next/navigation";

import CanvasWorkspace from "@/components/canvas/CanvasWorkspace";
import ProjectWorkspace from "@/components/ProjectWorkspace";
import { serverGet } from "@/lib/server-api";
import type { Asset, Placement, ProjectDetail } from "@/lib/api";

export const dynamic = "force-dynamic";

type CurrentUser = {
  email: string;
  role: string;
};

export default async function ProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const [projectResult, assetsResult, placementsResult, meResult] = await Promise.all([
    serverGet<ProjectDetail>(`/projects/${id}`),
    serverGet<Asset[]>("/assets"),
    serverGet<Placement[]>(`/projects/${id}/placements`),
    serverGet<CurrentUser>("/auth/me"),
  ]);

  if (!projectResult.ok) {
    // 401 = belum login; jangan disamakan dengan project yang tidak ada.
    if (projectResult.status === 401) redirect("/login");
    notFound();
  }

  const project = projectResult.data;
  const assets = assetsResult.ok ? assetsResult.data : [];
  const placements = placementsResult.ok ? placementsResult.data : [];
  const isAdmin = meResult.ok && meResult.data?.role === "admin";

  return (
    <>
      <CanvasWorkspace
        project={project}
        assets={assets}
        initialPlacements={placements}
        isAdmin={isAdmin}
      />
      <ProjectWorkspace project={project} initialAssets={assets} />
    </>
  );
}
